"""usage.json을 화면에 쓸 값과 문구로 바꾼다. 윈도우와 맥이 함께 쓴다."""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from collector.storage import Settings, load_settings

OUTDATED_AFTER = timedelta(minutes=15)
WARNING_PCT = 70
DANGER_PCT = 90
# 아이콘에 위에서부터 표시할 한도: (서비스 id, 한도 이름, 모델군, 표시 이름)
# 한도 이름이 None이거나 계정에 그 한도가 없으면 가장 많이 쓴 한도를 고른다.
ICON_LIMITS = [
    ("claude", "5시간 한도", None, "Claude"),
    ("chatgpt", "주간 한도", None, "ChatGPT"),
    ("antigravity", None, "Gemini", "Gemini"),
]


@dataclass
class Limit:
    label: str
    pct: float | None  # 알 수 없거나 이미 리셋됐으면 None
    reset_text: str
    group: str | None = None

    @property
    def level(self) -> str:
        return level_of(self.pct)

    @property
    def reached(self) -> bool:
        return self.pct is not None and self.pct >= 100


@dataclass
class Card:
    id: str
    name: str
    plan: str | None
    age: str  # 이 서비스의 값을 가져온 지 얼마나 됐는지
    limits: list[Limit]
    error_lines: list[str]


@dataclass
class Summary:
    cards: list[Card] = field(default_factory=list)
    updated_at: datetime | None = None
    outdated: bool = True
    settings: Settings = field(default_factory=Settings)

    def icon_bars(self) -> list[tuple[str, Limit | None]]:
        """아이콘에 그릴 (표시 이름, 한도) 목록. 값을 모르면 한도가 None이다."""
        bars = []
        for card_id, label, group, name in ICON_LIMITS:
            if not self.settings.uses(card_id):
                continue
            limits = [
                limit
                for card in self.cards
                if card.id == card_id
                for limit in card.limits
                if limit.group == group
            ]
            preferred = [limit for limit in limits if limit.label == label]
            known = [limit for limit in preferred or limits if limit.pct is not None]
            bars.append((name, max(known, key=lambda limit: limit.pct, default=None)))
        return bars

    def icon_title(self) -> str:
        lines = [
            f"{name} {limit.label} {percent(limit.pct)}" if limit else f"{name} 값 없음"
            for name, limit in self.icon_bars()
        ]
        return "\n".join(lines + ["갱신 지연"] * self.outdated)


def level_of(pct: float | None) -> str:
    if pct is None:
        return "unknown"
    if pct >= DANGER_PCT:
        return "danger"
    return "warning" if pct >= WARNING_PCT else "normal"


def load(path: Path, now: datetime | None = None) -> Summary:
    """파일이 없거나 깨졌으면 빈 요약을 돌려준다."""
    settings = load_settings(path.with_name("settings.json"))
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        return summarize(report, now, settings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return Summary(settings=settings)


def summarize(
    report: dict, now: datetime | None = None, settings: Settings | None = None
) -> Summary:
    now = now or datetime.now().astimezone()
    updated_at = datetime.fromisoformat(report["updated_at"])
    settings = settings or Settings()
    outdated = now - updated_at > OUTDATED_AFTER
    summary = Summary(updated_at=updated_at, outdated=outdated, settings=settings)
    for provider in report["providers"]:
        if not settings.uses(provider["id"]):
            continue
        limits = []
        for metric in provider["metrics"]:
            limit = make_limit(metric, now)
            # 모델별 추가 한도(예: Fable)는 쓰기 시작했을 때만 보여 준다.
            if "(" in limit.label and limit.pct == 0:
                continue
            limits.append(limit)
        fetched = provider.get("fetched_at")
        summary.cards.append(
            Card(
                id=provider["id"],
                name=provider["name"],
                plan=settings.plans.get(provider["id"]) or provider.get("plan"),
                age=age_text(now - datetime.fromisoformat(fetched)) if fetched else "",
                limits=limits,
                error_lines=[provider["error"]] if provider["error"] else [],
            )
        )
    return summary


def make_limit(metric: dict, now: datetime) -> Limit:
    pct = metric["used_pct"]
    reset = metric["resets_at"] and datetime.fromisoformat(metric["resets_at"])
    if reset and reset <= now:
        # 리셋된 뒤의 옛 사용률은 틀린 값이므로 보여 주지 않는다.
        pct, text = None, "리셋됨 · 갱신 대기"
    elif reset:
        text = f"{duration(reset - now)} 후 리셋"
    else:
        text = "아직 사용 안 함" if pct == 0 else "리셋 시각 알 수 없음"
    return Limit(metric["label"], pct, text, metric.get("group"))


def percent(value: float) -> str:
    # 반올림하면 89.6%가 90%로 보여 색 단계와 어긋나므로 버린다.
    return f"{int(value)}%"


def duration(delta: timedelta) -> str:
    minutes = max(1, int(delta.total_seconds() // 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}일 {hours}시간" if hours else f"{days}일"
    if hours:
        return f"{hours}시간 {minutes}분" if minutes else f"{hours}시간"
    return f"{minutes}분"


def age_text(delta: timedelta) -> str:
    return "방금" if delta < timedelta(minutes=1) else f"{duration(delta)} 전"


def updated_text(summary: Summary, now: datetime | None = None) -> str:
    if not summary.updated_at:
        return "수집된 데이터 없음"
    now = now or datetime.now().astimezone()
    late = " · 갱신 지연" if summary.outdated else ""
    return f"{age_text(now - summary.updated_at)} 갱신{late}"
