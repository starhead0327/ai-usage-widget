"""실패 격리, stale 처리, 저장, CLI 실행 테스트. 실제 계정은 쓰지 않는다."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

import pytest

from collector import cli, config, main, storage
from collector.providers.base import Metric, Provider
from collector.providers import claude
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
        dict,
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
        old(iso(hours=2), iso(hours=3)),  # 시계가 바뀌어 미래 시각으로 기록됨
        old("2030-01-01T00:00:00", None),  # 시간대 없음
        old("어제", None),
        {"id": "x", "fetched_at": iso(minutes=-1)},
        {"id": "x", "fetched_at": iso(minutes=-1), "metrics": None},
        {"id": "x", "fetched_at": iso(minutes=-1), "metrics": [{"used_pct": 1.0}]},
        {"id": "x", "fetched_at": None, "metrics": []},
    ],
)
def test_error_when_no_usable_previous_value(previous):
    assert main.with_stale(failed(), previous, NOW)["status"] == "error"


def test_save_replaces_file_and_leaves_no_temp(tmp_path):
    path = tmp_path / "sub" / "usage.json"
    storage.write_json({"a": "가"}, path)
    storage.write_json({"a": "나"}, path)
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": "나"}
    assert [p.name for p in path.parent.iterdir()] == ["usage.json"]


@pytest.mark.parametrize(
    "content",
    ["{broken", "[]", "{}", '{"providers": null}', '{"providers": [1, {}, {"id": "x"}]}'],
)
def test_once_recovers_from_malformed_previous_file(tmp_path, monkeypatch, content):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    providers = [Fake("x", RuntimeError()), Fake("good", [Metric("주간 한도", 1.0)])]
    monkeypatch.setattr(main, "all_providers", lambda: providers)
    config.usage_path().write_text(content, encoding="utf-8")
    assert main.main(["--once"]) == 0
    saved = json.loads(config.usage_path().read_text(encoding="utf-8"))
    assert [p["status"] for p in saved["providers"]] == ["error", "ok"]


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        (None, ["claude", "chatgpt"]),
        ({"services": ["chatgpt"]}, ["chatgpt"]),
        ({"services": []}, ["claude", "chatgpt"]),
        ({"services": ["없는 서비스"]}, ["claude", "chatgpt"]),
    ],
)
def test_once_collects_only_chosen_services(tmp_path, monkeypatch, settings, expected):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    providers = [Fake(id, [Metric("주간 한도", 1.0)]) for id in ("claude", "chatgpt")]
    monkeypatch.setattr(main, "all_providers", lambda: providers)
    if settings:
        config.settings_path().write_text(json.dumps(settings), encoding="utf-8")
    main.main(["--once"])
    saved = json.loads(config.usage_path().read_text(encoding="utf-8"))
    assert [p["id"] for p in saved["providers"]] == expected


def test_choice_changed_while_collecting_is_not_lost(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    storage.save_settings(storage.Settings(["claude"]), config.settings_path())

    class ChangesChoice(Fake):
        def collect(self):
            new = storage.Settings(["claude", "chatgpt"])
            storage.save_settings(new, config.settings_path())
            return super().collect()

    value = [Metric("주간 한도", 1.0)]
    providers = [ChangesChoice("claude", value), Fake("chatgpt", value)]
    monkeypatch.setattr(main, "all_providers", lambda: providers)
    main.main(["--once"])
    saved = json.loads(config.usage_path().read_text(encoding="utf-8"))
    assert [p["id"] for p in saved["providers"]] == ["claude", "chatgpt"]


@pytest.mark.skipif(not config.IS_WINDOWS, reason="윈도우 전용")
def test_finds_cli_installed_after_start(tmp_path, monkeypatch):
    (tmp_path / "newcli.cmd").write_text("@echo off")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(config, "extra_bin_dirs", list)
    monkeypatch.setattr(config, "current_path", str)
    with pytest.raises(cli.CliNotFound):
        cli.find("newcli")
    monkeypatch.setattr(config, "current_path", lambda: str(tmp_path))
    assert cli.find("newcli").lower() == str(tmp_path / "newcli.cmd").lower()


@pytest.mark.skipif(not config.IS_WINDOWS, reason="윈도우 전용")
def test_reads_registered_path():
    path = config.current_path().lower()
    assert "system32" in path and "%systemroot%" not in path


def test_settings_round_trip_and_broken_parts(tmp_path):
    path = tmp_path / "settings.json"
    settings = storage.Settings(["claude"], {"claude": "Max 5x"})
    storage.save_settings(settings, path)
    assert storage.load_settings(path) == settings
    path.write_text('{"services": "claude", "plans": {"claude": "Pro"}}', encoding="utf-8-sig")
    assert storage.load_settings(path) == storage.Settings(None, {"claude": "Pro"})
    for content in ("{broken", "[]", '{"plans": []}', "{}"):
        path.write_text(content, encoding="utf-8")
        assert storage.load_settings(path) == storage.Settings()


def test_once_without_console_when_all_fail(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main, "all_providers", lambda: [Fake("x", RuntimeError())])
    monkeypatch.setattr(sys, "stdout", None)  # pythonw
    assert main.main(["--once"]) == 1
    assert config.usage_path().exists()


def test_save_retries_while_file_is_locked(tmp_path, monkeypatch):
    attempts, replace = [], os.replace

    def locked_once(src, dst):
        attempts.append(dst)
        if len(attempts) == 1:
            raise PermissionError
        replace(src, dst)

    monkeypatch.setattr(os, "replace", locked_once)
    storage.write_json({}, tmp_path / "usage.json")
    assert len(attempts) == 2 and (tmp_path / "usage.json").exists()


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


def test_output_is_kept_when_background_child_holds_stdout(python_cli):
    child = "import time; time.sleep(6)"
    code = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {child!r}]); print('ok')"
    started = time.monotonic()
    assert cli.run("claude", ["-c", code]).strip() == "ok"
    assert time.monotonic() - started < 5


def test_output_without_newline_and_chatty_child(python_cli):
    child = "import time\nfor _ in range(12): print('x', flush=True); time.sleep(0.5)"
    code = (
        "import subprocess, sys; sys.stdout.write('{}'); sys.stdout.flush(); "
        f"subprocess.Popen([sys.executable, '-c', {child!r}])"
    )
    started = time.monotonic()
    assert cli.run("claude", ["-c", code]).startswith("{}")
    assert time.monotonic() - started < 5


def test_claude_stops_after_model_call(python_cli, monkeypatch):
    calls = []
    output = json.dumps({"num_turns": 1, "result": ""})
    monkeypatch.setattr(cli, "run", lambda *args: calls.append(args) or output)
    for _ in range(2):
        result = claude.ClaudeProvider().fetch()
        assert result.status == "error" and claude.BLOCK_FILE in result.error
    assert len(calls) == 1  # 두 번째부터는 CLI를 실행하지 않는다
    (python_cli / claude.BLOCK_FILE).unlink()
    claude.ClaudeProvider().fetch()
    assert len(calls) == 2


def test_codex_deadline_holds_while_output_floods(python_cli, monkeypatch):
    monkeypatch.setattr(config, "CLI_TIMEOUT_SEC", 2)
    original = cli.popen
    flood = "while True: print('{}')"
    monkeypatch.setattr(cli, "popen", lambda name, args, stdin: original(name, ["-c", flood], stdin))
    started = time.monotonic()
    assert "시간 초과" in ChatGPTProvider().fetch().error
    assert time.monotonic() - started < 10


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
    window = {"usedPercent": 9, "windowDurationMins": 10080}
    limits = {"rateLimits": {"primary": window, "planType": "prolite"}}
    patch_server(monkeypatch, {"id": 2, "result": limits})
    result = ChatGPTProvider().fetch()
    assert (result.status, result.metrics[0].used_pct, result.plan) == ("ok", 9.0, "Pro")


def test_codex_error_reply_is_not_leaked(python_cli, monkeypatch):
    patch_server(monkeypatch, {"id": 2, "error": {"message": "SECRET"}})
    result = ChatGPTProvider().fetch()
    assert result.status == "error" and "SECRET" not in result.error


def test_module_entrypoint():
    command = [sys.executable, "-m", "collector.main", "--dry-run"]
    out = subprocess.run(command, capture_output=True, check=True)
    assert json.loads(out.stdout.decode("utf-8"))["providers"]
