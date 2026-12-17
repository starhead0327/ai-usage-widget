"""서비스 선택 창 테스트. CLI는 실행하지 않는다."""

import sys
import time

import pytest
from PIL import Image

if sys.platform != "win32":
    pytest.skip("윈도우 전용", allow_module_level=True)

from collector import cli, config, storage
from collector.providers.base import Metric, Provider
from display.windows import setup_window
from display.windows.tray_app import create_root


class Fake(Provider):
    source = "fake"

    def __init__(self, id, outcome, plan=None):
        self.id, self.name, self.outcome, self.plan = id, id, outcome, plan

    def collect(self):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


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

    def finish_check():
        deadline = time.monotonic() + 5
        while len(results) < 3 and time.monotonic() < deadline:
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
    assert [row.status["text"] for row in rows.values()] == ["사용 가능", "확인 필요", "CLI 설치 필요"]
    assert "agy login" in rows["antigravity"].detail["text"]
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


def test_late_check_result_after_close_is_ignored(setup):
    setup.open()
    setup.close()
    setup.finish_check()
    setup.open()
    assert setup.window
