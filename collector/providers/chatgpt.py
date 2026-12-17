"""ChatGPT: Codex CLI의 app-server에 한도를 물어본다.

유료 플랜은 ChatGPT와 Codex가 사용량을 공유한다. Instant 텍스트 답변은 포함되지 않는다.
응답에는 계정 ID와 크레딧 잔액도 있으므로 필요한 값만 꺼내고 원문은 저장하지 않는다.
"""

import json
import queue
import subprocess
import time

from .. import cli, config
from .base import Metric, Provider, ProviderError, epoch_to_iso

PLANS = {
    "free": "Free",
    "go": "Go",
    "plus": "Plus",
    "prolite": "Pro",
    "pro": "Pro",
    "promax": "Pro Max",
    "team": "Team",
    "business": "Business",
    "enterprise": "Enterprise",
    "edu": "Edu",
}
CLIENT_INFO = {"name": "usage-check", "title": "usage-check", "version": "1.0.0"}


class ChatGPTProvider(Provider):
    id = "chatgpt"
    name = "ChatGPT"
    source = "Codex CLI: app-server account/rateLimits/read"

    def collect(self) -> list[Metric]:
        result = read_rate_limits()
        self.plan = PLANS.get((result.get("rateLimits") or {}).get("planType"))
        return parse(result)


def read_rate_limits() -> dict:
    proc = cli.popen("codex", ["app-server"], stdin=subprocess.PIPE)
    lines = cli.read_output(proc, proc.stdout.readline)
    deadline = time.monotonic() + config.CLI_TIMEOUT_SEC
    try:
        send(proc, {"id": 1, "method": "initialize", "params": {"clientInfo": CLIENT_INFO}})
        wait_result(lines, 1, deadline)
        send(proc, {"method": "initialized"})
        send(proc, {"id": 2, "method": "account/rateLimits/read"})
        return wait_result(lines, 2, deadline)
    finally:
        stop(proc)


def send(proc: subprocess.Popen, message: dict) -> None:
    try:
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
    except OSError as exc:
        raise ProviderError("codex app-server가 바로 종료됨") from exc


def wait_result(lines: queue.Queue, request_id: int, deadline: float) -> dict:
    while True:
        try:
            # 출력이 계속 쏟아져도 제한 시간을 지킨다.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise queue.Empty
            line = lines.get(timeout=remaining)
        except queue.Empty:
            raise ProviderError(f"codex 응답 시간 초과({config.CLI_TIMEOUT_SEC}초)") from None
        if line is None:
            raise ProviderError("codex app-server가 응답 없이 종료됨")
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        # 서버가 보내는 요청도 id를 쓰므로 method가 없는 응답만 받는다.
        if not isinstance(message, dict) or "method" in message or message.get("id") != request_id:
            continue
        if "error" in message:
            raise ProviderError("codex가 요청을 거부함. ChatGPT 로그인 상태 확인 필요")
        return message["result"]


def stop(proc: subprocess.Popen) -> None:
    """입력을 닫아 정상 종료를 기다리고, 안 끝나면 강제 종료한다."""
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    cli.kill_tree(proc)


def parse(result: dict) -> list[Metric]:
    by_id = result.get("rateLimitsByLimitId") or {}
    snapshots = list(by_id.items()) or [("codex", result["rateLimits"])]
    metrics = []
    for limit_id, snapshot in snapshots:
        scope = "" if limit_id == "codex" else f" ({snapshot.get('limitName') or limit_id})"
        for key in ("primary", "secondary"):
            window = snapshot.get(key)
            if window:
                label = window_label(window.get("windowDurationMins")) + scope
                reset = epoch_to_iso(window.get("resetsAt"))
                metrics.append(Metric(label, float(window["usedPercent"]), reset))
    return metrics


def window_label(minutes: int | None) -> str:
    if not minutes:
        return "한도"
    if minutes == 7 * 24 * 60:
        return "주간 한도"
    if minutes % (24 * 60) == 0:
        return f"{minutes // (24 * 60)}일 한도"
    if minutes % 60 == 0:
        return f"{minutes // 60}시간 한도"
    return f"{minutes}분 한도"
