"""provider별 파싱 테스트. 샘플은 실제 응답의 모양만 따르고 값은 모두 가짜다."""

import json
from datetime import datetime, timezone

import pytest

from collector.providers import antigravity, chatgpt, claude
from collector.providers.base import ProviderError

NOW = datetime(2030, 12, 30, 3, 0, tzinfo=timezone.utc)


def utc(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")


# --- Claude ---


def claude_output(result: str, **extra) -> str:
    base = {"is_error": False, "num_turns": 0, "total_cost_usd": 0, "result": result}
    return json.dumps({**base, **extra})


def test_claude_limits():
    text = (
        "You are currently using your subscription to power your Claude Code usage\n\n"
        "Current session: 42% used · resets Dec 30, 12:20pm (Asia/Seoul)\n"
        "Current week (all models): 7.5% used · resets Jan 2, 6pm (Asia/Seoul)\n"
        "Current week (Fable): 0% used\n\n"
        "  65% of your usage was at >150k context\n"
    )
    metrics = claude.parse(claude_output(text), NOW)
    assert [(m.label, m.used_pct) for m in metrics] == [
        ("5시간 한도", 42.0),
        ("주간 한도", 7.5),
        ("주간 한도 (Fable)", 0.0),
    ]
    assert utc(metrics[0].resets_at) == "2030-12-30 03:20"
    assert utc(metrics[1].resets_at) == "2031-01-02 09:00"  # 해가 바뀌는 경우
    assert metrics[2].resets_at is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12am (Asia/Seoul)", "2030-12-30 15:00"),  # 날짜 생략, 다음 자정
        ("12:30pm (Asia/Seoul)", "2030-12-30 03:30"),
        ("Dec 31 at 1am (UTC)", "2030-12-31 01:00"),
    ],
)
def test_claude_reset_formats(text, expected):
    assert utc(claude.parse_reset(text, NOW)) == expected


def test_claude_just_expired_reset_after_new_year():
    now = datetime(2031, 1, 1, 0, 1, tzinfo=timezone.utc)
    assert utc(claude.parse_reset("Dec 31, 11:59pm (UTC)", now)) == "2030-12-31 23:59"


@pytest.mark.parametrize("text", [None, "soon", "Feb 31, 6pm (UTC)", "6pm (Nowhere/City)"])
def test_claude_unknown_reset_is_none(text):
    assert claude.parse_reset(text, NOW) is None


@pytest.mark.parametrize(
    "output",
    [
        claude_output("Current session: 1% used", num_turns=1),  # 모델 호출로 처리됨
        claude_output("Current session: 1% used", is_error=True),
        claude_output("알 수 없는 문구"),
    ],
)
def test_claude_rejects_bad_output(output):
    with pytest.raises(ProviderError):
        claude.parse(output)


# --- ChatGPT ---


def test_chatgpt_weekly_only_and_no_private_fields():
    window = {"usedPercent": 2, "windowDurationMins": 10080, "resetsAt": 1924992000}
    snapshot = {"primary": window, "secondary": None, "credits": {"balance": "FAKE-BALANCE"}}
    metrics = chatgpt.parse(
        {"rateLimits": snapshot, "rateLimitsByLimitId": {"codex": snapshot}, "accountId": "FAKE-ID"}
    )
    assert len(metrics) == 1
    assert (metrics[0].label, metrics[0].used_pct) == ("주간 한도", 2.0)
    assert utc(metrics[0].resets_at) == "2031-01-01 00:00"
    assert "FAKE" not in repr(metrics)


def test_chatgpt_multiple_windows_and_limits():
    result = {
        "rateLimits": {},
        "rateLimitsByLimitId": {
            "codex": {
                "primary": {"usedPercent": 10, "windowDurationMins": 300},
                "secondary": {"usedPercent": 20, "windowDurationMins": 10080},
            },
            "other": {"limitName": "특별 모델", "primary": {"usedPercent": 30}},
        },
    }
    labels = [m.label for m in chatgpt.parse(result)]
    assert labels == ["5시간 한도", "주간 한도", "한도 (특별 모델)"]


def test_chatgpt_falls_back_to_single_snapshot():
    result = {"rateLimits": {"primary": {"usedPercent": 5, "windowDurationMins": 1440}}}
    assert [m.label for m in chatgpt.parse(result)] == ["1일 한도"]


# --- Antigravity ---


def agy_output(buckets: list, response: str = "") -> str:
    groups = [{"name": "Gemini Models", "buckets": buckets}]
    return json.dumps(
        {"status": "SUCCESS", "response": response, "command": {"data": {"groups": groups}}}
    )


def test_antigravity_converts_remaining_to_used():
    weekly = {
        "name": "Weekly Limit Remaining",
        "window": "weekly",
        "remaining_fraction": 0.75,
        "reset_time": "2031-01-01T00:00:00Z",
    }
    unused = {**weekly, "name": "Five Hour Limit Remaining", "window": "5h", "remaining_fraction": 1}
    first, second = antigravity.parse(agy_output([weekly, unused]))
    # 응답 순서와 상관없이 짧은 한도가 먼저 나온다.
    assert (first.group, first.label, first.used_pct) == ("Gemini", "5시간 한도", 0.0)
    assert first.resets_at is None
    assert (second.group, second.label, second.used_pct) == ("Gemini", "주간 한도", 25.0)
    assert utc(second.resets_at) == "2031-01-01 00:00"


def test_antigravity_missing_fraction_uses_text_or_stays_unknown():
    bucket = {"name": "Weekly Limit Remaining", "window": "weekly"}
    row = "Gemini Models\tWeekly Limit Remaining\t0%\t2031-01-01T00:00:00Z\n"
    assert antigravity.parse(agy_output([bucket], row))[0].used_pct == 100.0
    assert antigravity.parse(agy_output([bucket]))[0].used_pct is None


def test_antigravity_tolerates_empty_optional_fields():
    bucket = {
        "name": "Weekly Limit Remaining",
        "window": "weekly",
        "remaining_fraction": 0.5,
        "reset_time": "0001-01-01T00:00:00Z",
    }
    metric = antigravity.parse(agy_output([bucket], None))[0]
    assert (metric.used_pct, metric.resets_at) == (50.0, None)


def test_antigravity_failure_status():
    with pytest.raises(ProviderError):
        antigravity.parse(json.dumps({"status": "ERROR"}))
