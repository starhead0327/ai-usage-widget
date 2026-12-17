"""윈도우 트레이 앱. usage.json을 읽어 가장 높은 사용률을 아이콘에 표시한다.

python -m display.windows.tray_app
"""

import ctypes
import logging
import subprocess
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pystray
from PIL import Image, ImageDraw, ImageFont
from pystray._util import win32

from collector import config
from display import summary as view

ROOT = Path(__file__).resolve().parents[2]
POLL_SEC = 15
COLLECT_TIMEOUT_SEC = 180
ICON_SIZE = 64
TOOLTIP_MAX = 127  # 윈도우 툴팁 길이 제한
COLORS = {
    "normal": "#2563EB",
    "warning": "#B45309",
    "danger": "#DC2626",
    "unknown": "#64748B",
}
OUTDATED_COLOR = "#64748B"
ERROR_ALREADY_EXISTS = 183

log = logging.getLogger("tray")


class TrayIcon(pystray.Icon):
    """왼쪽 클릭으로도 메뉴를 열고, 열 때마다 내용을 새로 만든다."""

    _menu_open = False

    def _on_notify(self, wparam, lparam):
        # 메뉴가 열린 동안 다시 만들면 표시 중인 메뉴가 사라지므로 겹친 클릭은 무시한다.
        if lparam not in (win32.WM_LBUTTONUP, win32.WM_RBUTTONUP) or self._menu_open:
            return
        self._menu_open = True
        try:
            self.update_menu()
            super()._on_notify(wparam, win32.WM_RBUTTONUP)
        finally:
            self._menu_open = False


class App:
    def __init__(self) -> None:
        self.stopping = threading.Event()
        self.refreshing = threading.Lock()
        self.refresh_failed = False
        self.shown = None
        self.icon = TrayIcon("ai-usage-widget", menu=pystray.Menu(self.menu_items))
        self.update()

    def run(self) -> None:
        self.icon.run(setup=self.poll)

    def poll(self, icon: pystray.Icon) -> None:
        # 로그인 직후에는 작업 표시줄이 아직 없어 아이콘 등록이 실패할 수 있다.
        while not self.stopping.is_set():
            try:
                icon.visible = True
                break
            except OSError:
                self.stopping.wait(2)
        if view.load(config.usage_path()).outdated:
            self.refresh()
        while not self.stopping.wait(POLL_SEC):
            try:
                self.update()
            except Exception:
                log.exception("아이콘 갱신 실패")

    def update(self) -> None:
        summary = view.load(config.usage_path())
        title = summary.title + (" · 갱신 지연" if summary.outdated else "")
        state = (title, summary.level, summary.outdated)
        if state != self.shown:
            self.icon.icon = draw_icon(summary)
            self.icon.title = title[:TOOLTIP_MAX]
            self.shown = state

    def menu_items(self):
        summary = view.load(config.usage_path())
        for lines in summary.groups:
            for line in lines:
                yield info(line)
            yield pystray.Menu.SEPARATOR
        yield info(view.updated_text(summary))
        if self.refreshing.locked():
            yield pystray.MenuItem("새로고침 중...", None, enabled=False)
        else:
            failed = " (지난 시도 실패)" if self.refresh_failed else ""
            yield pystray.MenuItem(f"지금 새로고침{failed}", lambda: self.refresh())
        yield pystray.MenuItem("종료", lambda: self.quit())

    def refresh(self) -> None:
        if self.refreshing.acquire(blocking=False):
            threading.Thread(target=self._refresh, daemon=True).start()

    def _refresh(self) -> None:
        path = config.usage_path()
        try:
            before = view.load(path).updated_at
            subprocess.run(
                [sys.executable, "-m", "collector.main", "--once"],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=COLLECT_TIMEOUT_SEC,
                check=False,
            )
            # 서비스별 실패는 메뉴에 따로 나오므로, 여기서는 파일이 갱신됐는지만 본다.
            self.refresh_failed = view.load(path).updated_at == before
            self.update()
        except Exception:
            self.refresh_failed = True
            log.exception("새로고침 실패")
        finally:
            self.refreshing.release()

    def quit(self) -> None:
        self.stopping.set()
        self.icon.stop()


def info(text: str) -> pystray.MenuItem:
    """읽기만 하는 줄. 비활성화하면 글자가 흐려져서 눌러도 아무 일 없는 항목으로 둔다."""
    return pystray.MenuItem(text.replace("&", "&&"), lambda: None)


def draw_icon(summary: view.Summary) -> Image.Image:
    image = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    color = OUTDATED_COLOR if summary.outdated else COLORS[summary.level]
    draw.rounded_rectangle((0, 0, ICON_SIZE - 1, ICON_SIZE - 1), radius=14, fill=color)

    text = "?" if summary.top_pct is None else view.percent(summary.top_pct).rstrip("%")
    size = 50
    while True:
        font = load_font(size)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        if right - left <= ICON_SIZE - 6 or size <= 12:
            break
        size -= 2
    x = (ICON_SIZE - (right - left)) / 2 - left
    y = (ICON_SIZE - (bottom - top)) / 2 - top
    draw.text((x, y), text, font=font, fill="white")

    if summary.outdated:
        draw.ellipse((42, 0, 63, 21), fill="#F59E0B", outline="white", width=3)
    return image


def load_font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype("segoeuib.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def already_running() -> bool:
    """이름 있는 뮤텍스로 중복 실행을 막는다. 핸들은 프로세스가 끝날 때 닫힌다."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW(None, False, "Local\\ai-usage-widget-tray")
    return ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def main() -> int:
    if already_running():
        return 0
    path = config.data_dir()
    path.mkdir(parents=True, exist_ok=True)
    # pythonw에는 콘솔이 없어 오류를 파일에 남긴다.
    handler = RotatingFileHandler(
        path / "tray.log", maxBytes=100_000, backupCount=1, encoding="utf-8"
    )
    logging.basicConfig(
        handlers=[handler], level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s"
    )
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # 고해상도 화면에서 흐려지지 않게
    except OSError:
        pass
    try:
        App().run()
    except Exception:
        log.exception("트레이 앱 종료")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
