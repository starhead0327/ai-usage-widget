"""Antigravity: 공식 CLI의 agy usage --json을 읽는다(v1.5.22 이상)."""

import json
import re
from datetime import datetime

from .. import cli
from .base import Metric, Provider, ProviderError, local_iso

WINDOWS = {"5h": "5시간 한도", "weekly": "주간 한도"}
GROUPS = {"Claude and GPT models": "Claude·GPT", "Gemini Models": "Gemini"}


class AntigravityProvider(Provider):
    id = "antigravity"
    name = "Antigravity"
    source = "Antigravity CLI: agy usage --json"

    def collect(self) -> list[Metric]:
        return parse(cli.run("agy", ["usage", "--json"]))


def parse(stdout: str) -> list[Metric]:
    data = json.loads(stdout)
    if data.get("status") != "SUCCESS":
        raise ProviderError("agy가 오류를 반환함. 로그인 상태 확인 필요")
    text_rows = parse_text_rows(data.get("response") or "")

    metrics = []
    for group in data["command"]["data"]["groups"]:
        for bucket in group.get("buckets", []):
            remaining = bucket.get("remaining_fraction")
            if remaining is None:
                # 값이 0이면 필드가 생략될 수 있다. 0으로 단정하지 않고 텍스트 출력의 %를 쓴다.
                remaining = text_rows.get((group["name"], bucket["name"]))
            used = None if remaining is None else round((1 - remaining) * 100.0, 1)
            # 쓰지 않은 5시간 한도는 리셋 시각이 '지금부터 5시간 뒤'로 계속 밀려 의미가 없다.
            unused_5h = bucket.get("window") == "5h" and remaining == 1
            reset = None if unused_5h else parse_reset(bucket.get("reset_time"))
            label = WINDOWS.get(bucket.get("window"), bucket["name"])
            scope = GROUPS.get(group["name"], group["name"])
            metrics.append(Metric(label, used, reset, scope))
    # 모델군별로 묶고 짧은 한도를 먼저 둔다. 모르는 이름은 뒤로 보낸다.
    groups, windows = list(GROUPS.values()), list(WINDOWS.values())
    return sorted(metrics, key=lambda m: (position(groups, m.group), position(windows, m.label)))


def position(order: list[str], value: str) -> int:
    return order.index(value) if value in order else len(order)


def parse_text_rows(text: str) -> dict[tuple[str, str], float]:
    """'모델군<TAB>한도<TAB>99%<TAB>시각' 줄에서 남은 비율을 읽는다."""
    rows = {}
    for line in text.splitlines():
        cells = line.split("\t")
        match = re.fullmatch(r"(\d+(?:\.\d+)?)%", cells[2]) if len(cells) >= 3 else None
        if match:
            rows[cells[0], cells[1]] = float(match[1]) / 100
    return rows


def parse_reset(value: str | None) -> str | None:
    if not value or value.startswith("1970-"):
        return None
    try:
        return local_iso(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except (ValueError, OSError, OverflowError):
        return None  # 0001년 같은 빈 시각
