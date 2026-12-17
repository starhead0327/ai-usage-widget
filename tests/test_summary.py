"""표시 문구와 단계 계산 테스트. 값은 모두 가짜다."""

import json
from datetime import datetime, timedelta

import pytest

from collector.main import fake_report
from collector.storage import Settings
from display import summary as view

NOW = datetime(2030, 1, 10, 12, 0).astimezone()


def iso(**delta) -> str:
    return (NOW + timedelta(**delta)).isoformat()


def metric(label, pct, reset=None, group=None) -> dict:
    return {"label": label, "used_pct": pct, "resets_at": reset, "group": group}


def provider(*metrics, status="ok", error=None, **extra) -> dict:
    base = {"id": "x", "name": "서비스", "status": status, "error": error}
    return {**base, "fetched_at": iso(minutes=-42), "metrics": list(metrics), **extra}


def summarize(*providers, age_minutes=1, settings=None) -> view.Summary:
    report = {"updated_at": iso(minutes=-age_minutes), "providers": list(providers)}
    return view.summarize(report, NOW, settings)


def rows(card: view.Card) -> list[tuple]:
    return [(limit.label, limit.pct, limit.reset_text) for limit in card.limits]


def test_limits_and_reset_texts():
    result = summarize(
        provider(
            metric("주간", 40.0, iso(days=2, hours=3)),
            metric("5시간", 95.0, iso(minutes=-1)),
        ),
        provider(
            metric("모름", None),
            metric("일일", 71.9, iso(minutes=59, seconds=30), "모델군"),
        ),
    )
    assert rows(result.cards[0]) == [
        ("주간", 40.0, "2일 3시간 후 리셋"),
        ("5시간", None, "리셋됨 · 갱신 대기"),
    ]
    assert rows(result.cards[1]) == [
        ("모름", None, "리셋 시각 알 수 없음"),
        ("일일", 71.9, "59분 후 리셋"),
    ]


@pytest.mark.parametrize(
    ("pct", "level"),
    [(69.9, "normal"), (70, "warning"), (89.9, "warning"), (90, "danger"), (100, "danger")],
)
def test_levels(pct, level):
    result = summarize(provider(metric("주간", pct)))
    assert result.cards[0].limits[0].level == level
    assert result.cards[0].limits[0].reached == (pct == 100)


def test_unused_limits():
    limits = summarize(
        provider(
            metric("5시간 한도", 0.0),
            metric("주간 한도 (안 쓴 모델)", 0.0, iso(days=1)),
            metric("주간 한도 (쓴 모델)", 1.0, iso(days=1)),
        )
    )
    assert rows(limits.cards[0]) == [
        ("5시간 한도", 0.0, "아직 사용 안 함"),
        ("주간 한도 (쓴 모델)", 1.0, "1일 후 리셋"),
    ]


def test_failures_and_age_are_shown():
    result = summarize(
        provider(metric("주간", 10.0), status="stale", error="시간 초과"),
        provider(status="error", error="로그인 필요", fetched_at=None),
    )
    stale, failed = result.cards
    assert (stale.age, stale.error_lines, len(stale.limits)) == ("42분 전", ["시간 초과"], 1)
    assert (failed.age, failed.error_lines, failed.limits) == ("", ["로그인 필요"], [])


def test_plan_prefers_user_setting():
    cards = summarize(provider(plan="자동"), settings=Settings(plans={"x": "직접 입력"})).cards
    assert cards[0].plan == "직접 입력"
    assert summarize(provider(plan="자동")).cards[0].plan == "자동"
    assert summarize(provider()).cards[0].plan is None


@pytest.mark.parametrize("content", [None, "{broken", "[]", '{"plans": null}', '{"plans": []}'])
def test_broken_settings_do_not_hide_usage(tmp_path, content):
    path = tmp_path / "usage.json"
    path.write_text(json.dumps(fake_report()), encoding="utf-8")
    if content is not None:
        (tmp_path / "settings.json").write_text(content, encoding="utf-8")
    assert view.load(path).cards[0].plan == "가짜 요금제"


def test_outdated_after_15_minutes():
    assert not summarize(age_minutes=15).outdated
    late = summarize(age_minutes=16)
    assert late.outdated
    assert view.updated_text(late, NOW) == "16분 전 갱신 · 갱신 지연"


@pytest.mark.parametrize("content", [None, "{broken", "[]", "{}", '{"updated_at": 1, "providers": []}'])
def test_missing_or_broken_file(tmp_path, content):
    path = tmp_path / "usage.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    result = view.load(path)
    assert (result.cards, result.outdated) == ([], True)
    assert result.icon_title() == "Claude 값 없음\nChatGPT 값 없음\nGemini 값 없음\n갱신 지연"
    assert view.updated_text(result) == "수집된 데이터 없음"


def test_reads_collector_format(tmp_path):
    path = tmp_path / "usage.json"
    path.write_text(json.dumps(fake_report()), encoding="utf-8")
    result = view.load(path)
    assert result.icon_title() == "Claude 5시간 한도 42%\nChatGPT 주간 한도 78%\nGemini 값 없음"
    assert len(result.cards) == 4


def test_icon_bars_pick_requested_limits():
    result = summarize(
        provider(metric("5시간 한도", 20.0), metric("주간 한도", 99.0), id="claude"),
        provider(metric("5시간 한도", 88.0), metric("주간 한도", 2.0), id="chatgpt"),
        provider(
            metric("5시간 한도", 100.0, None, "Claude·GPT"),
            metric("5시간 한도", 4.0, None, "Gemini"),
            metric("주간 한도", 7.0, None, "Gemini"),
            id="antigravity",
        ),
    )
    bars = [(name, limit.label, limit.pct) for name, limit in result.icon_bars()]
    assert bars == [
        ("Claude", "5시간 한도", 20.0),
        ("ChatGPT", "주간 한도", 2.0),
        ("Gemini", "주간 한도", 7.0),  # 두 한도 중 더 많이 쓴 쪽
    ]


def test_only_chosen_services_are_shown():
    result = summarize(
        provider(metric("5시간 한도", 20.0), id="claude"),
        provider(metric("주간 한도", 2.0), id="chatgpt"),
        settings=Settings(services=["chatgpt", "antigravity"]),
    )
    assert [card.id for card in result.cards] == ["chatgpt"]
    assert [name for name, _ in result.icon_bars()] == ["ChatGPT", "Gemini"]


def test_icon_bar_falls_back_when_plan_has_no_such_limit():
    # 5시간 한도가 없는 요금제(예: Claude Ultra)
    result = summarize(provider(metric("주간 한도", 30.0), id="claude"))
    assert result.icon_bars()[0][1].label == "주간 한도"


def test_icon_bar_is_unknown_after_reset():
    result = summarize(
        provider(
            metric("5시간 한도", 95.0, iso(minutes=-1)), metric("주간 한도", 8.0), id="claude"
        )
    )
    assert result.icon_bars()[0] == ("Claude", None)
