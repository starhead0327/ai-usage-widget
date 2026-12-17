"""트레이 앱 테스트. 작업 표시줄에 아이콘을 띄우지 않고 로직만 확인한다."""

import json
import subprocess
import sys

import pytest
from PIL import ImageColor

if sys.platform != "win32":
    pytest.skip("윈도우 전용", allow_module_level=True)

from collector import config, storage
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
    assert app.icon.title == "Claude 값 없음\nChatGPT 값 없음\nGemini 값 없음\n갱신 지연"
    write_report()
    app.update()
    assert app.icon.title == "Claude 5시간 한도 42%\nChatGPT 주간 한도 78%\nGemini 값 없음"


def test_window_errors_are_logged(app, caplog):
    app.root.after(0, lambda: 1 / 0)
    app.root.update()
    assert "ZeroDivisionError" in caplog.text


def test_right_click_menu(app):
    assert texts(app) == ["지금 새로고침", "서비스·요금제 설정", "종료"]


def test_saved_settings_apply_to_icon_and_recollect(app, monkeypatch):
    runs = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: runs.append(1))
    monkeypatch.setattr(tray_app.threading, "Thread", FakeThread)
    storage.save_settings(storage.Settings(["claude"]), config.settings_path())
    app.refreshing.acquire()  # 이미 수집 중
    app.settings_saved()
    assert app.icon.title == "Claude 값 없음\n갱신 지연"
    assert runs == []
    app.refreshing.release()
    app.refreshing.acquire()
    app.refresh_again = True
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (runs.append(1), again(app, runs)))
    app._refresh()
    assert len(runs) == 2  # 수집 중에 설정이 바뀌면 한 번 더 수집한다


def again(app, runs) -> None:
    if len(runs) == 1:
        app.settings_saved()


class FakeThread:
    """스레드 대신 바로 실행한다."""

    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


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


def icon_summary(pct, outdated=False) -> view.Summary:
    limits = [] if pct is None else [view.Limit("5시간 한도", pct, "")]
    card = view.Card("claude", "Claude", None, "", limits, [])
    return view.Summary(cards=[card], outdated=outdated)


@pytest.mark.parametrize("services", [["claude"], ["claude", "chatgpt"], None])
def test_icon_draws_one_bar_per_chosen_service(services):
    summary = icon_summary(None)
    summary.settings.services = services
    image = tray_app.draw_icon(summary)
    track = ImageColor.getrgb(tray_app.BAR_TRACK)
    column = [image.getpixel((32, y))[:3] == track for y in range(64)]
    edges = sum(1 for above, here in zip([False, *column], column) if here and not above)
    assert edges == 2 * len(services or "123")  # 값을 모르는 막대는 위아래 테두리만 있다


def filled_columns(image, color=tray_app.BAR_COLORS["Claude"]) -> int:
    """첫 번째 막대의 가운데 줄에서 채워진 칸 수."""
    color = ImageColor.getrgb(color)
    return sum(image.getpixel((x, 13))[:3] == color for x in range(64))


def test_icon_bar_length_follows_usage():
    lengths = [filled_columns(tray_app.draw_icon(icon_summary(p))) for p in (None, 0, 1, 50, 89)]
    assert lengths[:2] == [0, 0]
    assert 0 < lengths[2] < 10
    assert abs(lengths[3] - 26) <= 1
    assert lengths[4] > 40


def test_every_icon_bar_has_its_own_color():
    names = [name for name, _ in view.Summary().icon_bars()]
    assert len({tray_app.BAR_COLORS[name] for name in names}) == 3


def test_icon_bar_turns_red_from_90_percent():
    red = tray_app.DANGER_COLOR
    below, danger, late = (
        tray_app.draw_icon(icon_summary(pct, outdated))
        for pct, outdated in ((89.9, False), (90, False), (90, True))
    )
    assert filled_columns(below, red) == 0 < filled_columns(below)
    assert filled_columns(danger) == 0 < filled_columns(danger, red)
    assert filled_columns(late, red) == 0


def test_icon_marks_outdated_data():
    fresh, late = (tray_app.draw_icon(icon_summary(50, outdated)) for outdated in (False, True))
    assert fresh.size == late.size == (64, 64)
    assert filled_columns(late) == 0
    assert late.getpixel((52, 10))[:3] == (245, 158, 11)
