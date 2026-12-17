"""트레이 앱 테스트. 작업 표시줄에 아이콘을 띄우지 않고 로직만 확인한다."""

import json
import subprocess
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("윈도우 전용", allow_module_level=True)

from collector import config
from collector.main import fake_report
from display import summary as view
from display.windows import tray_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    return tray_app.App()


def write_report() -> None:
    config.usage_path().write_text(json.dumps(fake_report()), encoding="utf-8")


def texts(app) -> list[str]:
    return [item.text for item in app.menu_items() if item is not tray_app.pystray.Menu.SEPARATOR]


def test_update_follows_file(app):
    assert app.icon.title == "AI 사용량 없음 · 갱신 지연"
    write_report()
    app.update()
    assert app.icon.title == "AI 78% · ChatGPT 주간 한도"


def test_menu_lists_everything(app):
    write_report()
    lines = texts(app)
    assert any(line.startswith("Claude · 5시간 한도 · 42%") for line in lines)
    assert "Antigravity · 가짜 로그인 오류" in lines
    assert lines[-3:] == ["마지막 갱신 방금", "지금 새로고침", "종료"]


def test_refresh_runs_collector_and_reports_failure(app, monkeypatch):
    commands = []

    def succeed(command, **kwargs):
        commands.append(command)
        assert "새로고침 중..." in texts(app)
        write_report()

    monkeypatch.setattr(subprocess, "run", succeed)
    app.refreshing.acquire()
    app._refresh()
    assert commands[0][1:] == ["-m", "collector.main", "--once"]
    assert "지금 새로고침" in texts(app)

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: None)  # 파일이 갱신되지 않음
    app.refreshing.acquire()
    app._refresh()
    assert "지금 새로고침 (지난 시도 실패)" in texts(app)


def test_click_opens_fresh_menu_once(app, monkeypatch):
    calls = []

    def popup(self, wparam, lparam):
        calls.append(lparam)
        self._on_notify(0, tray_app.win32.WM_LBUTTONUP)  # 메뉴가 열린 동안 다시 클릭

    monkeypatch.setattr(tray_app.pystray.Icon, "_on_notify", popup)
    monkeypatch.setattr(app.icon, "update_menu", lambda: calls.append("rebuild"))
    app.icon._on_notify(0, tray_app.win32.WM_LBUTTONUP)
    assert calls == ["rebuild", tray_app.win32.WM_RBUTTONUP]


@pytest.mark.parametrize("pct", [None, 0, 7, 78, 100])
@pytest.mark.parametrize("outdated", [True, False])
def test_icon_digits_fit(pct, outdated):
    image = tray_app.draw_icon(view.Summary(top_pct=pct, outdated=outdated))
    assert image.size == (64, 64)
    # 양쪽 가장자리 열에는 흰 글자가 닿지 않아야 한다.
    for x in (0, 63):
        assert all(image.getpixel((x, y))[:3] != (255, 255, 255) for y in range(24, 64))
