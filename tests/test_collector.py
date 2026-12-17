"""실패 격리, stale 처리, 저장, CLI 실행 테스트. 실제 계정은 쓰지 않는다."""

import json
import subprocess
import sys
import time
from datetime import datetime, timedelta

import pytest

from collector import cli, config, main
from collector.providers.base import Metric, Provider
from collector.providers.chatgpt import ChatGPTProvider

NOW = datetime.now().astimezone()


def iso(**delta) -> str:
    return (NOW + timedelta(**delta)).isoformat(timespec="seconds")


class Fake(Provider):
    source = "fake"

    def __init__(self, id, outcome):
        self.id = self.name = id
        self.outcome = outcome

    def collect(self):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def test_one_failure_does_not_affect_others():
    report = main.collect(
        [
            Fake("good", [Metric("주간 한도", 1.0)]),
            Fake("bad", RuntimeError("SECRET-TOKEN")),
            Fake("missing", cli.CliNotFound("없음")),
            Fake("empty", []),
        ],
        None,
    )
    statuses = {p["id"]: p["status"] for p in report["providers"]}
    assert statuses == {"good": "ok", "bad": "error", "missing": "unsupported", "empty": "error"}
    assert "SECRET-TOKEN" not in json.dumps(report)


def failed() -> dict:
    return Fake("x", RuntimeError()).fetch().to_dict()


def old(fetched_at: str, *resets: str | None) -> dict:
    metrics = [{"label": str(i), "used_pct": 5.0, "resets_at": r} for i, r in enumerate(resets)]
    return {"id": "x", "status": "ok", "metrics": metrics, "fetched_at": fetched_at}


def test_recent_value_becomes_stale_without_reset_windows():
    previous = old(iso(minutes=-10), iso(hours=1), iso(minutes=-1), None)
    result = main.with_stale(failed(), previous, NOW)
    assert result["status"] == "stale"
    assert [m["label"] for m in result["metrics"]] == ["0", "2"]
    assert result["error"] and result["fetched_at"] == iso(minutes=-10)


@pytest.mark.parametrize(
    "previous",
    [
        None,
        old(iso(minutes=-config.STALE_MAX_AGE_MIN - 1), iso(hours=1)),  # 너무 오래됨
        old(iso(minutes=-10), iso(minutes=-1)),  # 모두 리셋됨
    ],
)
def test_error_when_no_usable_previous_value(previous):
    assert main.with_stale(failed(), previous, NOW)["status"] == "error"


def test_save_replaces_file_and_leaves_no_temp(tmp_path):
    path = tmp_path / "sub" / "usage.json"
    main.save({"a": "가"}, path)
    main.save({"a": "나"}, path)
    assert main.load_previous(path) == {"a": "나"}
    assert [p.name for p in path.parent.iterdir()] == ["usage.json"]


def test_broken_previous_file_is_ignored(tmp_path):
    path = tmp_path / "usage.json"
    path.write_text("{broken", encoding="utf-8")
    assert main.load_previous(path) is None


def test_dry_run_prints_without_saving(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    assert main.main(["--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert {p["status"] for p in report["providers"]} == {"ok", "stale", "error", "unsupported"}
    assert not list(tmp_path.iterdir())


# --- 가짜 CLI로 실제 프로세스 실행 ---


@pytest.fixture
def python_cli(tmp_path, monkeypatch):
    """CLI를 파이썬으로 바꿔 실제 계정 없이 프로세스 처리를 시험한다."""
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    for name in ("CLAUDE", "CODEX"):
        monkeypatch.setenv(f"AI_USAGE_WIDGET_{name}_BIN", sys.executable)
    return tmp_path


def test_cli_hides_api_key_and_reports_exit_code(python_cli, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    code = "import os; print('ANTHROPIC_API_KEY' in os.environ)"
    assert cli.run("claude", ["-c", code]).strip() == "False"
    with pytest.raises(cli.CliError, match="종료 코드 3"):
        cli.run("claude", ["-c", "raise SystemExit(3)"])


def test_timeout_kills_child_processes(python_cli, monkeypatch):
    monkeypatch.setattr(config, "CLI_TIMEOUT_SEC", 2)
    started_file, finished_file = python_cli / "started", python_cli / "finished"
    child = (
        f"import time; open({str(started_file)!r}, 'w').close(); "
        f"time.sleep(5); open({str(finished_file)!r}, 'w').close()"
    )
    parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    with pytest.raises(cli.CliError, match="시간 초과"):
        cli.run("claude", ["-c", parent])
    time.sleep(5)
    assert started_file.exists() and not finished_file.exists()


FAKE_SERVER = """
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if m.get("id") == 1:
        print("not json")
        print(json.dumps({"id": 2, "method": "server/request"}))
        print(json.dumps({"id": 1, "result": {}}), flush=True)
    elif m.get("id") == 2:
        print(json.dumps(REPLY), flush=True)
"""


def patch_server(monkeypatch, reply: dict) -> None:
    original = cli.popen
    code = FAKE_SERVER.replace("REPLY", repr(reply))
    monkeypatch.setattr(cli, "popen", lambda name, args, stdin: original(name, ["-c", code], stdin))


def test_codex_handshake(python_cli, monkeypatch):
    limits = {"rateLimits": {"primary": {"usedPercent": 9, "windowDurationMins": 10080}}}
    patch_server(monkeypatch, {"id": 2, "result": limits})
    result = ChatGPTProvider().fetch()
    assert (result.status, result.metrics[0].used_pct) == ("ok", 9.0)


def test_codex_error_reply_is_not_leaked(python_cli, monkeypatch):
    patch_server(monkeypatch, {"id": 2, "error": {"message": "SECRET"}})
    result = ChatGPTProvider().fetch()
    assert result.status == "error" and "SECRET" not in result.error


def test_module_entrypoint():
    command = [sys.executable, "-m", "collector.main", "--dry-run"]
    out = subprocess.run(command, capture_output=True, check=True)
    assert json.loads(out.stdout.decode("utf-8"))["providers"]
