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
from display.windows import panel, tray_app
from display.windows.window import monitor_at


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    app = tray_app.App()
    yield app
    app.root.destroy()


def write_report() -> None:
    config.usage_path().write_text(json.dumps(fake_report()), encoding="utf-8")


def texts(app) -> list[str]:
    return [item.text for item in app.menu_items() if item is not tray_app.pystray.Menu.SEPARATOR]


def test_update_follows_file(app):
    assert app.icon.title == "AI 사용량 없음 · 갱신 지연"
    write_report()
    app.update()
    assert app.icon.title == "AI 78% · ChatGPT 주간 한도"


def test_right_click_menu(app):
    assert texts(app) == ["지금 새로고침", "종료"]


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


def test_left_click_opens_panel_and_right_click_opens_fresh_menu(app, monkeypatch):
    left, right = tray_app.win32.WM_LBUTTONUP, tray_app.win32.WM_RBUTTONUP
    calls = []

    def popup(self, wparam, lparam):
        calls.append("menu")
        self._on_notify(0, right)  # 메뉴가 열린 동안 다시 클릭
        self._on_notify(0, left)

    monkeypatch.setattr(tray_app.pystray.Icon, "_on_notify", popup)
    monkeypatch.setattr(tray_app.win32, "SetForegroundWindow", lambda hwnd: None)
    monkeypatch.setattr(app.icon, "update_menu", lambda: calls.append("rebuild"))
    app.icon.on_click = lambda x, y: calls.append("panel")
    app.icon._on_notify(0, left)
    app.icon._on_notify(0, right)
    assert calls == ["panel", "rebuild", "menu"]


def test_panel_toggle_fits_screen_and_ignores_closing_click(app, monkeypatch):
    write_report()
    window = app.panel
    work, _ = monitor_at(0, 0)
    window.toggle(work.right, work.bottom)
    window.window.update_idletasks()
    assert window.visible
    assert window.photo.height() <= work.bottom - work.top
    window.hide()  # 아이콘을 누르는 순간 포커스를 잃어 닫힌 상황
    window.toggle(work.right, work.bottom)
    assert not window.visible
    window.hidden_at -= 1
    window.toggle(work.right, work.bottom)
    assert window.visible
    window.hide()


def test_failed_icon_registration_is_reported(app, monkeypatch):
    results = iter([0, 0, 1, 1])  # 등록, 확인 순서로 두 번 시도
    monkeypatch.setattr(tray_app.win32, "Shell_NotifyIcon", lambda code, data: next(results))
    with pytest.raises(OSError):
        app.icon._show()
    app.icon._show()


@pytest.mark.parametrize("scale", [1.0, 1.25, 2.0])
def test_panel_renders_all_states(app, scale):
    for summary in (view.Summary(), view.summarize(fake_report())):
        image = panel.render(summary, scale)
        assert image.size == (
            round(panel.WIDTH * scale),
            round(panel.panel_height(summary) * scale),
        )


@pytest.mark.parametrize("pct", [None, 0, 7, 78, 100])
@pytest.mark.parametrize("outdated", [True, False])
def test_icon_digits_fit(pct, outdated):
    image = tray_app.draw_icon(view.Summary(top_pct=pct, outdated=outdated))
    assert image.size == (64, 64)
    # 양쪽 가장자리 열에는 흰 글자가 닿지 않아야 한다.
    for x in (0, 63):
        assert all(image.getpixel((x, y))[:3] != (255, 255, 255) for y in range(24, 64))
