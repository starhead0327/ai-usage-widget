"""서비스 선택 창 테스트. CLI는 실행하지 않는다."""

import sys
import threading
import time

import pytest
from PIL import Image

if sys.platform != "win32":
    pytest.skip("윈도우 전용", allow_module_level=True)

from collector import cli, config, storage
from collector.providers.base import Metric, Provider
from display.windows import services, setup_window
from display.windows.tray_app import create_root


class Fake(Provider):
    source = "fake"

    def __init__(self, id, outcome, plan=None):
        self.id, self.name, self.outcome, self.plan = id, id, outcome, plan

    def collect(self):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def fail(self, *args):
        raise self.outcome


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    providers = [
        Fake("claude", [Metric("주간 한도", 1.0)]),
        Fake("chatgpt", RuntimeError(), "Pro"),
        Fake("antigravity", cli.CliNotFound("없음")),
    ]
    monkeypatch.setattr(setup_window, "all_providers", lambda: providers)
    root = create_root()
    root.withdraw()
    results, saved = [], []
    window = setup_window.SetupWindow(
        root,
        lambda *call: results.append(call),
        lambda: saved.append(1),
        lambda: Image.new("RGBA", (64, 64)),
    )
    window.saved = saved

    def finish_check(count=3):
        deadline = time.monotonic() + 5
        while len(results) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        while results:
            action, *args = results.pop()
            action(*args)
        root.update_idletasks()

    window.finish_check = finish_check
    yield window
    root.destroy()


def load() -> storage.Settings:
    return storage.load_settings(config.settings_path())


def test_first_run_preselects_available_services(setup):
    setup.open()
    setup.finish_check()
    rows = setup.rows
    assert {id: row.selected.get() for id, row in rows.items()} == {
        "claude": True,
        "chatgpt": False,
        "antigravity": False,
    }
    assert [row.status["text"] for row in rows.values()] == ["사용 가능", "확인 필요", "설치 필요"]
    assert [row.connect["text"] for row in rows.values() if row.connect.winfo_manager()] == [
        "로그인",
        "설치하고 로그인",
    ]
    assert rows["antigravity"].link.winfo_manager() and not rows["chatgpt"].link.winfo_manager()


def test_check_does_not_override_user_choice(setup):
    setup.open()
    setup.rows["antigravity"].selected.set(True)
    setup.select("antigravity")
    setup.finish_check()
    assert not setup.rows["claude"].selected.get()


def test_plan_checkboxes_are_exclusive_and_saved(setup):
    setup.open()
    for service_id, name in (("claude", "Pro"), ("claude", "Max 5x"), ("chatgpt", "Plus")):
        row = setup.rows[service_id]
        row.selected.set(True)
        row.plan_buttons[name].invoke()
    setup.save()
    assert load() == storage.Settings(
        ["claude", "chatgpt"], {"claude": "Max 5x", "chatgpt": "Plus"}
    )
    assert setup.saved == [1] and setup.window is None


def test_unchecking_plan_returns_to_automatic(setup):
    setup.open()
    row = setup.rows["chatgpt"]
    row.plan_buttons["Plus"].invoke()
    row.plan_buttons["Plus"].invoke()
    assert row.plan() == setup_window.AUTO and row.plans[setup_window.AUTO].get()
    claude = setup.rows["claude"]
    claude.plan_buttons["Pro"].invoke()
    claude.plan_buttons["Pro"].invoke()
    assert not any(variable.get() for variable in claude.plans.values())


def test_requires_a_service(setup):
    setup.open()
    setup.save()
    assert setup.window and "하나 이상" in setup.message["text"]
    assert load().services is None and setup.saved == []


def test_reopen_shows_saved_choice_and_keeps_custom_plan(setup):
    saved = storage.Settings(["chatgpt"], {"claude": "직접 적은 이름", "chatgpt": "Pro 100"})
    storage.save_settings(saved, config.settings_path())
    setup.open()
    setup.finish_check()
    assert not setup.rows["claude"].selected.get()  # 사용 가능해도 저장된 선택을 따른다
    setup.save()
    assert load() == saved


@pytest.mark.parametrize("size", [(1366, 728), (1280, 672), (2560, 1504)])
def test_window_fits_small_screens(setup, monkeypatch, size):
    work = setup_window.wintypes.RECT(0, 0, *size)
    monkeypatch.setattr(setup_window, "monitor_at", lambda x, y: (work, 2.0))
    setup.open()
    setup.finish_check()
    for service_id, row in setup.rows.items():
        row.selected.set(True)
        setup.select(service_id)
        row.detail.configure(text="오류 안내\n로그인 안내")
        row.detail.pack()
    setup.window.update_idletasks()
    title_bar = 32 * setup.scale
    assert setup.window.winfo_reqheight() + title_bar <= size[1]


@pytest.mark.parametrize(
    ("size", "scale"), [((1366, 720), 1.0), ((1920, 1008), 1.5), ((2560, 1504), 2.0)]
)
def test_save_button_stays_above_taskbar(setup, monkeypatch, size, scale):
    work = setup_window.wintypes.RECT(0, 0, *size)
    monkeypatch.setattr(setup_window, "monitor_at", lambda x, y: (work, scale))
    for provider in setup_window.all_providers():
        provider.outcome = RuntimeError()  # 안내가 가장 길게 나오는 경우
    setup.open()
    setup.finish_check()
    for row in setup.rows.values():
        row.selected.set(True)
        setup.show_plans(row)
    setup.window.update()
    window = setup.window
    assert window.winfo_y() >= 0
    assert window.winfo_rooty() + window.winfo_reqheight() <= size[1]


def test_check_again_is_disabled_while_checking(setup):
    setup.open()
    assert setup.again["state"] == "disabled"
    setup.finish_check()
    assert setup.again["state"] == "normal"


def test_save_failure_keeps_window_open(setup, monkeypatch):
    setup.open()
    setup.rows["claude"].selected.set(True)
    monkeypatch.setattr(storage, "write_json", Fake("x", PermissionError()).fail)
    setup.save()
    assert setup.window and "저장하지 못했습니다" in setup.message["text"]
    assert setup.saved == []


def test_can_reopen_after_open_fails(setup, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(setup, "place", Fake("x", RuntimeError()).fail)
        with pytest.raises(RuntimeError):
            setup.open()
    assert setup.window is None
    setup.open()
    assert setup.window and len(setup.rows) == 3


def test_late_check_result_after_close_is_ignored(setup):
    setup.open()
    setup.close()
    setup.finish_check()
    setup.open()
    assert setup.window


def test_connect_button_runs_console_then_rechecks(setup, monkeypatch):
    opened, release = [], threading.Event()

    def console(service_id):
        opened.append(service_id)
        release.wait(5)

    monkeypatch.setattr(services, "connect_in_console", console)
    setup.open()
    setup.finish_check()
    row = setup.rows["antigravity"]
    row.connect.invoke()
    setup.connect("antigravity")  # 두 번 눌러도 창은 하나만 연다
    assert row.selected.get() and not row.connect.winfo_manager()
    setup.check()  # 진행 중인 서비스는 빼고 확인한다
    setup.finish_check(2)
    assert row.status["text"] == "진행 중..."

    provider = next(p for p in setup.providers if p.id == "antigravity")
    provider.outcome = [Metric("주간 한도", 1.0)]
    release.set()
    setup.finish_check(1)  # 창이 닫힘
    setup.finish_check(1)  # 다시 확인한 결과
    assert opened == ["antigravity"]
    assert row.status["text"] == "사용 가능" and not row.detail.winfo_manager()


def test_connect_finishing_after_window_closed(setup, monkeypatch):
    monkeypatch.setattr(services, "connect_in_console", lambda service_id: None)
    setup.open()
    setup.finish_check()
    setup.rows["chatgpt"].connect.invoke()
    setup.close()
    setup.finish_check(1)
    assert setup.window is None and not setup.connecting
    assert setup.saved == [1]  # 바로 다시 수집한다


def test_reopening_while_connecting_keeps_service_selected(setup, monkeypatch):
    storage.save_settings(storage.Settings(["claude"]), config.settings_path())
    release = threading.Event()
    monkeypatch.setattr(services, "connect_in_console", lambda service_id: release.wait(5))
    setup.open()
    setup.finish_check()
    setup.rows["chatgpt"].connect.invoke()
    setup.close()
    setup.open()
    assert setup.rows["chatgpt"].selected.get()
    release.set()
