"""패널 이미지를 작업 표시줄 위에 띄우는 창. 모든 메서드는 Tk 스레드에서 부른다."""

import ctypes
import time
import tkinter as tk
from collections.abc import Callable
from ctypes import wintypes

from PIL import ImageTk

from display.summary import Summary
from display.windows import panel

EDGE = 10  # 화면 가장자리와의 간격(배율 100% 기준)
REDRAW_MS = 15_000
REOPEN_GUARD_SEC = 0.4
MONITOR_DEFAULTTONEAREST = 2
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2


class MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class PanelWindow:
    def __init__(
        self,
        root: tk.Tk,
        load: Callable[[], Summary],
        is_refreshing: Callable[[], bool],
        on_refresh: Callable[[], None],
    ) -> None:
        self.load, self.is_refreshing, self.on_refresh = load, is_refreshing, on_refresh
        self.visible = False
        self.hover = False
        self.hidden_at = 0.0
        self.scale = 1.0
        self.anchor = (0, 0)
        self.timer = None
        self.photo = None

        self.window = tk.Toplevel(root, background=panel.BACKGROUND)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.label = tk.Label(self.window, borderwidth=0, highlightthickness=0)
        self.label.pack()
        self.window.bind("<FocusOut>", lambda event: self.hide())
        self.window.bind("<Escape>", lambda event: self.hide())
        self.label.bind("<Motion>", lambda event: self.set_hover(self.on_button(event)))
        self.label.bind("<Leave>", lambda event: self.set_hover(False))
        self.label.bind("<Button-1>", lambda event: self.on_button(event) and self.on_refresh())

    def toggle(self, x: int, y: int) -> None:
        # 패널이 열린 채 아이콘을 누르면 포커스를 잃어 먼저 닫힌다. 그 클릭으로 다시 열지 않는다.
        if self.visible:
            self.hide()
        elif time.monotonic() - self.hidden_at > REOPEN_GUARD_SEC:
            self.show(x, y)

    def show(self, x: int, y: int) -> None:
        self.anchor = (x, y)
        self.visible, self.hover = True, False
        self.redraw()
        self.window.deiconify()
        self.round_corners()
        self.window.lift()
        self.window.focus_force()

    def hide(self) -> None:
        if not self.visible:
            return
        self.visible = False
        self.hidden_at = time.monotonic()
        self.window.withdraw()
        if self.timer:
            self.window.after_cancel(self.timer)
            self.timer = None

    def redraw(self) -> None:
        """내용을 다시 그리고 크기에 맞춰 자리를 잡는다. 열려 있는 동안 주기적으로 반복한다."""
        if not self.visible:
            return
        if self.timer:
            self.window.after_cancel(self.timer)
        self.timer = self.window.after(REDRAW_MS, self.redraw)

        summary = self.load()
        work, dpi_scale = monitor_at(*self.anchor)
        # 화면보다 길면 전체가 보이도록 줄인다.
        room = work.bottom - work.top - 2 * EDGE * dpi_scale
        self.scale = min(dpi_scale, room / panel.panel_height(summary))
        image = panel.render(summary, self.scale, self.is_refreshing(), self.hover)
        self.photo = ImageTk.PhotoImage(image, master=self.window)
        self.label.configure(image=self.photo)

        gap = round(EDGE * dpi_scale)
        x = min(max(self.anchor[0] - image.width // 2, work.left + gap), work.right - image.width - gap)
        y = min(max(self.anchor[1], work.top + gap), work.bottom - image.height - gap)
        self.window.geometry(f"{image.width}x{image.height}+{x}+{y}")

    def on_button(self, event: tk.Event) -> bool:
        left, top, right, bottom = (v * self.scale for v in panel.REFRESH_BOX)
        return left <= event.x < right and top <= event.y < bottom

    def set_hover(self, hover: bool) -> None:
        if hover != self.hover:
            self.hover = hover
            self.label.configure(cursor="hand2" if hover else "")
            self.redraw()

    def round_corners(self) -> None:
        """윈도우 11의 둥근 모서리와 그림자를 쓴다. 윈도우 10에서는 각진 창으로 보인다."""
        hwnd = int(self.window.wm_frame(), 16)
        value = ctypes.c_int(DWMWCP_ROUND)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(value),
            ctypes.sizeof(value),
        )


def monitor_at(x: int, y: int) -> tuple[wintypes.RECT, float]:
    """좌표가 있는 모니터의 작업 영역(작업 표시줄 제외)과 배율을 돌려준다."""
    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]
    monitor = user32.MonitorFromPoint(wintypes.POINT(x, y), MONITOR_DEFAULTTONEAREST)
    info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    user32.GetMonitorInfoW(monitor, ctypes.byref(info))
    dpi_x, dpi_y = wintypes.UINT(96), wintypes.UINT(96)
    ctypes.windll.shcore.GetDpiForMonitor(
        wintypes.HMONITOR(monitor), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
    )
    return info.rcWork, dpi_x.value / 96
