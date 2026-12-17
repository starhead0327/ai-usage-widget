"""usage.json을 화면에 쓸 문구로 바꾼다. 윈도우와 맥이 함께 쓴다."""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

OUTDATED_AFTER = timedelta(minutes=15)
WARNING_PCT = 70
DANGER_PCT = 90


@dataclass
class Summary:
    top_pct: float | None = None  # 모든 한도 중 가장 높은 사용률
    top_label: str = ""
    groups: list[list[str]] = field(default_factory=list)  # 서비스별 메뉴 줄
    updated_at: datetime | None = None
    outdated: bool = True

    @property
    def level(self) -> str:
        if self.top_pct is None:
            return "unknown"
        if self.top_pct >= DANGER_PCT:
            return "danger"
        return "warning" if self.top_pct >= WARNING_PCT else "normal"

    @property
    def title(self) -> str:
        if self.top_pct is None:
            return "AI 사용량 없음"
        return f"AI {percent(self.top_pct)} · {self.top_label}"


def load(path: Path, now: datetime | None = None) -> Summary:
    """파일이 없거나 깨졌으면 빈 요약을 돌려준다."""
    try:
        return summarize(json.loads(path.read_text(encoding="utf-8")), now)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return Summary()


def summarize(report: dict, now: datetime | None = None) -> Summary:
    now = now or datetime.now().astimezone()
    updated_at = datetime.fromisoformat(report["updated_at"])
    summary = Summary(updated_at=updated_at, outdated=now - updated_at > OUTDATED_AFTER)
    for provider in report["providers"]:
        name, lines = provider["name"], []
        for metric in provider["metrics"]:
            pct = metric["used_pct"]
            reset = metric["resets_at"] and datetime.fromisoformat(metric["resets_at"])
            expired = bool(reset) and reset <= now
            parts = [name, metric["label"]]
            if expired:
                # 리셋된 뒤의 옛 사용률은 틀린 값이므로 보여 주지 않는다.
                parts.append("리셋됨, 갱신 대기")
            else:
                parts.append("사용률 알 수 없음" if pct is None else percent(pct))
                if reset:
                    parts.append(f"{duration(reset - now)} 후 리셋")
                if pct is not None and (summary.top_pct is None or pct > summary.top_pct):
                    summary.top_pct, summary.top_label = pct, f"{name} {metric['label']}"
            lines.append(" · ".join(parts))
        if provider["status"] == "stale":
            fetched = datetime.fromisoformat(provider["fetched_at"])
            lines.append(f"{name} · {fetched:%H:%M} 값 · {provider['error']}")
        elif provider["error"]:
            lines.append(f"{name} · {provider['error']}")
        summary.groups.append(lines)
    return summary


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


def updated_text(summary: Summary, now: datetime | None = None) -> str:
    if not summary.updated_at:
        return "수집된 데이터 없음"
    now = now or datetime.now().astimezone()
    age = now - summary.updated_at
    text = "방금" if age < timedelta(minutes=1) else f"{duration(age)} 전"
    late = " · 갱신 지연" if summary.outdated else ""
    return f"마지막 갱신 {text}{late}"
