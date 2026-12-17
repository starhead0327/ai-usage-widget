"""Claude: 공식 CLI의 /usage 출력에서 한도를 읽는다.

출력은 사람이 읽는 문장이라 문구가 바뀌면 파싱이 실패할 수 있다.
"""

import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .. import cli, config
from .base import Metric, Provider, ProviderError, local_iso

ARGS = [
    "-p",
    "/usage",
    "--output-format",
    "json",
    "--no-session-persistence",
    "--setting-sources",
    "",  # 사용자 훅과 플러그인을 실행하지 않는다
    "--strict-mcp-config",
    "--tools",
    "",
]

LINE = re.compile(
    r"^Current (?P<window>session|week)(?: \((?P<scope>[^)]+)\))?: "
    r"(?P<pct>\d+(?:\.\d+)?)% used(?:\s+·\s+resets (?P<reset>.+))?$"
)
RESET = re.compile(
    r"^(?:(?P<month>[A-Z][a-z]{2}) (?P<day>\d{1,2})(?:, (?P<year>\d{4}))?(?:,| at) )?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?P<ampm>am|pm) \((?P<zone>[^)]+)\)$"
)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


BLOCK_FILE = "claude-blocked"


class ModelCallError(ProviderError):
    def __init__(self) -> None:
        super().__init__(f"/usage가 모델 호출로 처리되어 수집 중단. 재개하려면 {BLOCK_FILE} 파일 삭제")


class ClaudeProvider(Provider):
    id = "claude"
    name = "Claude"
    source = "Claude Code CLI: claude -p /usage"

    def collect(self) -> list[Metric]:
        marker = config.data_dir() / BLOCK_FILE
        if marker.exists():
            raise ModelCallError
        try:
            return parse(cli.run("claude", ARGS))
        except ModelCallError:
            # 다음 예약 실행이 한도를 또 쓰지 않도록 사용자가 지울 때까지 멈춘다.
            marker.touch()
            raise


def parse(stdout: str, now: datetime | None = None) -> list[Metric]:
    data = json.loads(stdout)
    if data.get("is_error"):
        raise ProviderError("Claude Code가 오류를 반환함. 로그인 상태 확인 필요")
    # /usage가 로컬 명령이 아니라 모델 프롬프트로 처리되면 조회할 때마다 한도를 쓰게 된다.
    if data.get("num_turns") or data.get("total_cost_usd"):
        raise ModelCallError

    metrics = []
    for line in data["result"].splitlines():
        match = LINE.match(line.strip())
        if not match:
            continue
        if match["window"] == "session":
            label = "5시간 한도"
        elif match["scope"] in (None, "all models"):
            label = "주간 한도"
        else:
            label = f"주간 한도 ({match['scope']})"
        metrics.append(Metric(label, float(match["pct"]), parse_reset(match["reset"], now)))
    if not metrics:
        raise ProviderError("/usage 출력에 한도가 없음. 로그인 상태나 CLI 버전 확인 필요")
    return metrics


def parse_reset(text: str | None, now: datetime | None = None) -> str | None:
    """'Dec 21, 6pm (Asia/Seoul)' 같은 문구를 ISO 시각으로 바꾼다. 모르는 형식이면 None."""
    match = RESET.match(text.strip()) if text else None
    if not match:
        return None
    try:
        zone = ZoneInfo(match["zone"])
        now = now.astimezone(zone) if now else datetime.now(zone)
        hour = int(match["hour"]) % 12 + (12 if match["ampm"] == "pm" else 0)
        minute = int(match["minute"] or 0)
        if not match["month"]:
            reset = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if reset < now - timedelta(hours=1):
                reset += timedelta(days=1)
            return local_iso(reset)
        month, day = MONTHS.index(match["month"]) + 1, int(match["day"])
        year = int(match["year"] or now.year)
        reset = datetime(year, month, day, hour, minute, tzinfo=zone)
        # 연도가 생략되므로 해가 바뀌는 시기에는 지금과 가까운 해로 맞춘다.
        if not match["year"] and abs(reset - now) > timedelta(days=180):
            reset = reset.replace(year=year + (1 if reset < now else -1))
        return local_iso(reset)
    except (ValueError, ZoneInfoNotFoundError):
        return None
