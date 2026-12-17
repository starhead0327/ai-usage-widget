"""윈도우 트레이 앱. 아이콘에 한도 세 개를 막대로 표시하고, 클릭하면 패널을 연다.

python -m display.windows.tray_app
"""

import ctypes
import logging
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pystray
from PIL import Image, ImageDraw
from pystray._util import win32

from collector import config, storage
from display import summary as view
from display.windows import panel
from display.windows.setup_window import SetupWindow
from display.windows.window import PanelWindow

ROOT = Path(__file__).resolve().parents[2]
POLL_SEC = 15
COLLECT_TIMEOUT_SEC = 180
ICON_SIZE = 64
TOOLTIP_MAX = 127  # 윈도우 툴팁 길이 제한
SMOOTH = 4  # 크게 그린 뒤 줄여 가장자리를 매끈하게 한다
BAR_TRACK = "#5A5E69"
BAR_COLORS = {"Claude": "#F5824A", "ChatGPT": "#FFFFFF", "Gemini": "#4C8DFF"}
DANGER_COLOR = "#FF2D2D"  # Claude의 주황과 구별되도록 패널보다 진하게
OUTDATED_COLOR = "#B4B8C2"
ERROR_ALREADY_EXISTS = 183

log = logging.getLogger("tray")


class TrayIcon(pystray.Icon):
    """왼쪽 클릭은 패널, 오른쪽 클릭은 메뉴를 연다."""

    _menu_open = False
    on_click: Callable[[int, int], None]

    def _show(self) -> None:
        # pystray는 등록 실패를 알려 주지 않으므로 결과를 직접 확인한다.
        super()._show()
        if not self.registered():
            raise OSError("트레이 아이콘을 등록하지 못함")

    def registered(self) -> bool:
        """아이콘이 작업 표시줄에 있는지 툴팁을 다시 보내 확인한다."""
        data = win32.NOTIFYICONDATAW(
            cbSize=ctypes.sizeof(win32.NOTIFYICONDATAW),
            hWnd=self._hwnd,
            hID=id(self),
            uFlags=win32.NIF_TIP,
            szTip=self.title,
        )
        return bool(win32.Shell_NotifyIcon(win32.NIM_MODIFY, data))

    def _on_notify(self, wparam, lparam):
        # 메뉴가 열린 동안 다시 만들면 표시 중인 메뉴가 사라지므로 겹친 클릭은 무시한다.
        if self._menu_open:
            return
        if lparam == win32.WM_LBUTTONUP:
            point = wintypes.POINT()
            win32.GetCursorPos(ctypes.byref(point))
            # 클릭을 받은 앱만 창을 앞으로 가져올 수 있으므로 여기서 먼저 권한을 쓴다.
            win32.SetForegroundWindow(self._hwnd)
            self.on_click(point.x, point.y)
        elif lparam == win32.WM_RBUTTONUP:
            self._menu_open = True
            try:
                self.update_menu()
                super()._on_notify(wparam, lparam)
            finally:
                self._menu_open = False


class App:
    def __init__(self) -> None:
        self.stopping = threading.Event()
        self.refreshing = threading.Lock()
        self.updating = threading.Lock()
        self.refresh_failed = False
        self.refresh_again = False
        self.shown = None
        self.root = create_root()
        self.root.withdraw()
        self.root.report_callback_exception = log_exception
        self.panel = PanelWindow(self.root, self.load, self.refreshing.locked, self.refresh)
        self.setup = SetupWindow(
            self.root, self.on_tk, self.settings_saved, lambda: draw_icon(self.load())
        )
        self.icon = TrayIcon("ai-usage-widget", menu=pystray.Menu(self.menu_items))
        self.icon.on_click = lambda x, y: self.on_tk(self.panel.toggle, x, y)
        self.update()

    def run(self) -> None:
        """Tk는 메인 스레드에서, 트레이 아이콘은 별도 스레드에서 돈다."""
        self.icon.run_detached(setup=self.poll)
        if storage.load_settings(config.settings_path()).services is None:
            self.root.after(500, self.setup.open)  # 처음 실행
        try:
            self.root.mainloop()
        finally:
            self.stopping.set()
            self.icon.stop()

    def on_tk(self, action: Callable, *args) -> None:
        """다른 스레드에서 Tk 스레드로 작업을 넘긴다."""
        try:
            self.root.after(0, action, *args)
        except (RuntimeError, tk.TclError):
            log.warning("화면 작업을 넘기지 못함: %s", getattr(action, "__name__", action))

    @staticmethod
    def load() -> view.Summary:
        return view.load(config.usage_path())

    def poll(self, icon: pystray.Icon) -> None:
        # 로그인 직후에는 작업 표시줄이 아직 준비되지 않아 아이콘 등록이 실패할 수 있다.
        while not self.stopping.is_set():
            try:
                icon.visible = True
                break
            except OSError:
                self.stopping.wait(2)
        if self.load().outdated:
            self.refresh()
        while not self.stopping.wait(POLL_SEC):
            try:
                if not icon.registered():
                    icon._show()  # 탐색기가 다시 시작된 경우
                self.update()
            except Exception:
                log.exception("아이콘 갱신 실패")

    def update(self) -> None:
        with self.updating:  # 주기 갱신과 새로고침이 겹칠 수 있다
            summary = self.load()
            title = summary.icon_title()
            if title != self.shown:
                self.icon.icon = draw_icon(summary)
                self.icon.title = title[:TOOLTIP_MAX]
                self.shown = title

    def menu_items(self):
        if self.refreshing.locked():
            yield pystray.MenuItem("새로고침 중...", None, enabled=False)
        else:
            failed = " (지난 시도 실패)" if self.refresh_failed else ""
            yield pystray.MenuItem(f"지금 새로고침{failed}", lambda: self.refresh())
        yield pystray.MenuItem("서비스·요금제 설정", lambda: self.on_tk(self.setup.open))
        yield pystray.MenuItem("종료", lambda: self.quit())

    def settings_saved(self) -> None:
        self.update()
        self.refresh_again = True  # 이미 수집 중이면 바뀐 설정으로 한 번 더 수집한다
        self.refresh()

    def refresh(self) -> None:
        if self.refreshing.acquire(blocking=False):
            self.on_tk(self.panel.redraw)
            threading.Thread(target=self._refresh, daemon=True).start()

    def _refresh(self) -> None:
        self.refresh_again = False
        try:
            before = modified(config.usage_path())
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
            # 서비스별 실패는 패널에 따로 나오므로, 여기서는 파일이 갱신됐는지만 본다.
            self.refresh_failed = modified(config.usage_path()) == before
            self.update()
        except Exception:
            self.refresh_failed = True
            log.exception("새로고침 실패")
        finally:
            self.refreshing.release()
            self.on_tk(self.panel.redraw)
        if self.refresh_again:
            self.refresh()

    def quit(self) -> None:
        self.on_tk(self.root.quit)


def log_exception(*exc_info) -> None:
    """Tk는 버튼 처리 중의 오류를 콘솔에만 쓰는데 pythonw에는 콘솔이 없다."""
    log.error("화면 처리 실패", exc_info=exc_info)


def modified(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def create_root() -> tk.Tk:
    """Tk 초기화 파일을 읽다 드물게 실패할 때가 있어 몇 번 다시 시도한다."""
    for _ in range(4):
        try:
            return tk.Tk()
        except tk.TclError:
            log.warning("Tk 초기화 재시도")
            time.sleep(0.5)
    return tk.Tk()


def draw_icon(summary: view.Summary) -> Image.Image:
    """선택한 서비스의 한도를 가로 막대로 쌓는다. 작업 표시줄에서는 16-32픽셀로 줄어든다."""
    bars = summary.icon_bars()
    size = ICON_SIZE * SMOOTH
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), 12 * SMOOTH, panel.BACKGROUND)
    left, right = 6 * SMOOTH, size - 6 * SMOOTH
    # 막대가 적으면 두껍게 그리고 세로 가운데에 모은다.
    gap = 5 if len(bars) > 2 else 8
    height = {1: 24, 2: 20}.get(len(bars), 14) * SMOOTH
    start = (size - len(bars) * height - (len(bars) - 1) * gap * SMOOTH) // 2
    for index, (name, limit) in enumerate(bars):
        top = start + index * (height + gap * SMOOTH)
        box = (left, top, right - 1, top + height - 1)
        if limit is None:
            draw.rounded_rectangle(box, 4 * SMOOTH, outline=BAR_TRACK, width=2 * SMOOTH)
            continue
        draw.rounded_rectangle(box, 4 * SMOOTH, BAR_TRACK)
        if limit.pct > 0:
            # 트랙 모양대로 잘라, 조금만 써도 왼쪽 끝이 보이게 한다.
            width = max(6 * SMOOTH, round((right - left) * min(limit.pct, 100) / 100))
            mask = Image.new("L", (size, size), 0)
            ImageDraw.Draw(mask).rounded_rectangle(box, 4 * SMOOTH, 255)
            mask.paste(0, (left + width, 0, size, size))
            color = DANGER_COLOR if limit.level == "danger" else BAR_COLORS[name]
            if summary.outdated:
                color = OUTDATED_COLOR
            image.paste(color, (0, 0), mask)
    if summary.outdated:
        dot = tuple(v * SMOOTH for v in (42, 0, 63, 21))
        draw.ellipse(dot, fill="#F59E0B", outline="white", width=3 * SMOOTH)
    return image.resize((ICON_SIZE, ICON_SIZE), Image.Resampling.BOX)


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
