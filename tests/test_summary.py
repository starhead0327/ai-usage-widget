"""표시 문구와 단계 계산 테스트. 값은 모두 가짜다."""

import json
from datetime import datetime, timedelta

import pytest

from collector.main import fake_report
from display import summary as view

NOW = datetime(2030, 1, 10, 12, 0).astimezone()


def iso(**delta) -> str:
    return (NOW + timedelta(**delta)).isoformat()


def provider(*metrics, status="ok", error=None) -> dict:
    return {
        "name": "서비스",
        "status": status,
        "error": error,
        "fetched_at": iso(minutes=-30),
        "metrics": [{"label": a, "used_pct": b, "resets_at": c} for a, b, c in metrics],
    }


def summarize(*providers, age_minutes=1) -> view.Summary:
    report = {"updated_at": iso(minutes=-age_minutes), "providers": list(providers)}
    return view.summarize(report, NOW)


def test_top_is_highest_known_unexpired_value():
    result = summarize(
        provider(("주간", 40.0, iso(days=2, hours=3)), ("5시간", 95.0, iso(minutes=-1))),
        provider(("모름", None, None), ("일일", 71.9, iso(minutes=59, seconds=30))),
    )
    assert (result.top_pct, result.title, result.level) == (71.9, "AI 71% · 서비스 일일", "warning")
    assert result.groups == [
        ["서비스 · 주간 · 40% · 2일 3시간 후 리셋", "서비스 · 5시간 · 리셋됨, 갱신 대기"],
        ["서비스 · 모름 · 사용률 알 수 없음", "서비스 · 일일 · 71% · 59분 후 리셋"],
    ]


@pytest.mark.parametrize(
    ("pct", "level"),
    [(69.9, "normal"), (70, "warning"), (89.9, "warning"), (90, "danger"), (100, "danger")],
)
def test_levels(pct, level):
    assert summarize(provider(("주간", pct, None))).level == level


def test_failures_are_shown():
    result = summarize(
        provider(("주간", 10.0, None), status="stale", error="시간 초과"),
        provider(status="error", error="로그인 필요"),
    )
    assert result.groups == [
        ["서비스 · 주간 · 10%", "서비스 · 11:30 값 · 시간 초과"],
        ["서비스 · 로그인 필요"],
    ]


def test_outdated_after_15_minutes():
    assert not summarize(age_minutes=15).outdated
    late = summarize(age_minutes=16)
    assert late.outdated
    assert view.updated_text(late, NOW) == "마지막 갱신 16분 전 · 갱신 지연"


@pytest.mark.parametrize("content", [None, "{broken", "[]", "{}", '{"updated_at": 1, "providers": []}'])
def test_missing_or_broken_file(tmp_path, content):
    path = tmp_path / "usage.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    result = view.load(path)
    assert (result.top_pct, result.level, result.outdated) == (None, "unknown", True)
    assert view.updated_text(result) == "수집된 데이터 없음"


def test_reads_collector_format(tmp_path):
    path = tmp_path / "usage.json"
    path.write_text(json.dumps(fake_report()), encoding="utf-8")
    result = view.load(path)
    assert result.title == "AI 78% · ChatGPT 주간 한도"
    assert len(result.groups) == 4
