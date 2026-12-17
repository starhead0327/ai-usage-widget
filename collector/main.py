"""모든 provider를 실행해 usage.json으로 저장한다.

python -m collector.main --once      실제 계정으로 한 번 수집
python -m collector.main --dry-run   인증 없이 가짜 데이터를 화면에만 출력
"""

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from . import config
from .providers import Provider, all_providers
from .providers.base import now_iso


def collect(providers: list[Provider], previous: dict | None) -> dict:
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        results = [r.to_dict() for r in pool.map(lambda p: p.fetch(), providers)]
    old = {p["id"]: p for p in (previous or {}).get("providers", [])}
    return build_report([with_stale(r, old.get(r["id"])) for r in results])


def build_report(providers: list[dict]) -> dict:
    return {"updated_at": now_iso(), "host": platform.node(), "providers": providers}


def with_stale(result: dict, old: dict | None, now: datetime | None = None) -> dict:
    """일시적으로 실패하면 최근 성공값을 stale로 다시 쓴다. 오류 내용은 그대로 남긴다."""
    if result["status"] != "error" or not old or not old.get("fetched_at"):
        return result
    now = now or datetime.now().astimezone()
    age = now - datetime.fromisoformat(old["fetched_at"])
    if age > timedelta(minutes=config.STALE_MAX_AGE_MIN):
        return result
    # 이미 리셋된 한도의 옛 사용률은 틀린 값이므로 뺀다.
    metrics = [
        m
        for m in old["metrics"]
        if not m["resets_at"] or datetime.fromisoformat(m["resets_at"]) > now
    ]
    if not metrics:
        return result
    return {**result, "status": "stale", "metrics": metrics, "fetched_at": old["fetched_at"]}


def load_previous(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def save(report: dict, path: Path) -> None:
    """표시 앱이 쓰다 만 파일을 읽지 않도록 임시 파일에 쓴 뒤 교체한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="usage-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(report, file, ensure_ascii=False, indent=2)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                # 윈도우에서는 표시 앱이 파일을 읽는 순간 교체가 막힐 수 있다.
                if attempt == 4:
                    raise
                time.sleep(0.2)
    finally:
        Path(tmp).unlink(missing_ok=True)


def fake_report() -> dict:
    """화면 개발용 가짜 데이터. 네 가지 상태를 모두 담는다."""
    now = datetime.now().astimezone()

    def metric(label: str, pct: float, hours: float) -> dict:
        reset = (now + timedelta(hours=hours)).isoformat(timespec="seconds")
        return {"label": label, "used_pct": pct, "resets_at": reset}

    def provider(id: str, name: str, status: str, metrics: list, error: str | None = None) -> dict:
        return {
            "id": id,
            "name": name,
            "status": status,
            "source": "가짜 데이터",
            "metrics": metrics,
            "error": error,
            "fetched_at": now.isoformat(timespec="seconds") if metrics else None,
        }

    claude = [metric("5시간 한도", 42, 3), metric("주간 한도", 18, 96)]
    chatgpt = [metric("주간 한도", 78, 50)]
    return build_report(
        [
            provider("claude", "Claude", "ok", claude),
            provider("chatgpt", "ChatGPT", "stale", chatgpt, "가짜 시간 초과"),
            provider("antigravity", "Antigravity", "error", [], "가짜 로그인 오류"),
            provider("example", "미설치 예시", "unsupported", [], "가짜 CLI를 찾을 수 없음"),
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m collector.main")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="한 번 수집해 usage.json에 저장")
    mode.add_argument("--dry-run", action="store_true", help="가짜 데이터를 출력(저장 안 함)")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.dry_run:
        print(json.dumps(fake_report(), ensure_ascii=False, indent=2))
        return 0

    path = config.usage_path()
    report = collect(all_providers(), load_previous(path))
    save(report, path)
    # 작업 스케줄러에서 pythonw로 실행하면 표준 출력이 없다.
    if sys.stdout:
        for p in report["providers"]:
            values = ", ".join(f"{m['label']} {m['used_pct']}%" for m in p["metrics"])
            detail = " / ".join(filter(None, [values, p["error"]]))
            print(f"[{p['status']}] {p['name']}: {detail}")
        print(f"저장: {path}")
    return 0 if any(p["status"] == "ok" for p in report["providers"]) else 1


if __name__ == "__main__":
    sys.exit(main())
