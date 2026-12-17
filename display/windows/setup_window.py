"""사용할 서비스와 요금제를 고르는 창. 처음 실행할 때와 메뉴에서 연다."""

import ctypes
import logging
import threading
import tkinter as tk
import webbrowser
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageTk

from collector import config, storage
from collector.providers import Provider, all_providers
from collector.providers.base import ProviderResult
from display.windows import panel, services
from display.windows.services import AUTO, SERVICES, Service
from display.windows.window import monitor_at

FONT = "Malgun Gothic"
ACCENT = "#4C8DFF"
OK_COLOR = panel.LEVEL_COLORS["normal"]
WARN_COLOR = panel.LEVEL_COLORS["warning"]
PLANS_PER_ROW = 4
MAX_HEIGHT = 740  # 세 서비스를 모두 고르고 안내까지 나올 때의 높이(배율 100% 기준)
DWMWA_USE_IMMERSIVE_DARK_MODE = 20

log = logging.getLogger("setup")


@dataclass
class Row:
    """서비스 하나의 화면 요소와 선택 상태."""

    service: Service
    selected: tk.BooleanVar
    status: tk.Label
    detail: tk.Label
    link: tk.Label
    connect: tk.Button
    plan_area: tk.Frame
    plans: dict[str, tk.BooleanVar] = field(default_factory=dict)
    plan_buttons: dict[str, tk.Checkbutton] = field(default_factory=dict)

    def plan(self) -> str:
        return next((name for name, var in self.plans.items() if var.get()), AUTO)


class SetupWindow:
    def __init__(
        self,
        root: tk.Tk,
        on_tk: Callable[..., None],
        on_saved: Callable[[], None],
        window_icon: Callable[[], Image.Image],
    ) -> None:
        self.root, self.on_tk, self.on_saved = root, on_tk, on_saved
        self.window_icon = window_icon
        self.window: tk.Toplevel | None = None
        self.rows: dict[str, Row] = {}
        self.providers: list[Provider] = []
        self.images: dict[str, ImageTk.PhotoImage] = {}
        self.touched = False  # 사용자가 직접 고르기 시작했는지
        self.check_id = 0
        self.checking: set[str] = set()  # 아직 결과가 오지 않은 서비스
        self.connecting: set[str] = set()  # 설치·로그인 창이 열려 있는 서비스

    # --- 열고 닫기 ---

    def open(self) -> None:
        if self.window:
            self.window.deiconify()
            self.window.lift()
            self.window.focus_force()
            return
        self.settings = storage.load_settings(config.settings_path())
        self.touched = self.settings.services is not None
        self.providers = all_providers()
        pointer = self.root.winfo_pointerxy()
        self.work, scale = monitor_at(*pointer)
        # 작은 화면에서는 저장 버튼이 잘리지 않도록 전체를 줄인다.
        self.scale = min(scale, (self.work.bottom - self.work.top) / MAX_HEIGHT)
        try:
            self.build()
            self.place()
            self.check()
        except Exception:
            self.close()  # 덜 만들어진 창이 남으면 다시 열 수 없다
            raise

    def close(self) -> None:
        if self.window:
            self.check_id += 1  # 진행 중인 확인 결과를 버린다
            self.window.destroy()
            self.window, self.rows, self.images = None, {}, {}

    def save(self) -> None:
        chosen = [service_id for service_id, row in self.rows.items() if row.selected.get()]
        if not chosen:
            self.message.configure(text="서비스를 하나 이상 선택하세요.")
            return
        # 선택을 해제한 서비스의 요금제도 남겨 두어 다시 켰을 때 그대로 쓴다.
        plans = {service_id: row.plan() for service_id, row in self.rows.items()}
        settings = storage.Settings(chosen, {k: v for k, v in plans.items() if v})
        try:
            storage.save_settings(settings, config.settings_path())
        except OSError:
            self.message.configure(text="설정을 저장하지 못했습니다. 다시 시도하세요.")
            return
        self.close()
        self.on_saved()

    # --- 화면 구성 ---

    def px(self, value: float) -> int:
        return round(value * self.scale)

    def add_image(self, name: str, image: Image.Image) -> None:
        # Tk는 참조가 사라진 이미지를 지우므로 창이 열린 동안 들고 있는다.
        self.images[name] = ImageTk.PhotoImage(image, master=self.window)

    def font(self, size: float, weight: str = "normal") -> tuple:
        return (FONT, -self.px(size), weight)

    def text(self, parent: tk.Widget, text: str, size: float, color: str, **options) -> tk.Label:
        weight = options.pop("weight", "normal")
        return tk.Label(
            parent,
            text=text,
            font=self.font(size, weight),
            foreground=color,
            background=parent["background"],
            borderwidth=0,
            **options,
        )

    def build(self) -> None:
        self.window = window = tk.Toplevel(self.root, background=panel.BACKGROUND)
        window.withdraw()
        window.title("AI 사용량 위젯 설정")
        window.resizable(False, False)
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.bind("<Escape>", lambda event: self.close())
        window.bind("<Return>", lambda event: self.save())
        for checked in (False, True):
            self.add_image(f"plan_{checked}", checkbox(self.px(15), checked))
            for provider in self.providers:
                image = service_image(provider.id, self.px(19), self.px(8), checked)
                self.add_image(f"{provider.id}_{checked}", image)
        self.add_image("window", self.window_icon())
        window.iconphoto(False, self.images["window"])

        body = tk.Frame(window, background=panel.BACKGROUND, padx=self.px(18), pady=self.px(16))
        body.pack(fill="both", expand=True)
        title = self.text(body, "사용하는 AI 서비스를 선택하세요", 17, panel.TEXT, weight="bold")
        title.pack(anchor="w")
        guide = "선택한 서비스만 표시합니다. 나중에 아이콘을 오른쪽 클릭해 바꿀 수 있습니다."
        self.text(body, guide, 12, panel.MUTED).pack(anchor="w", pady=(self.px(4), self.px(12)))
        for provider in self.providers:
            self.rows[provider.id] = self.build_row(body, provider)

        self.message = self.text(body, "", 12, panel.LEVEL_COLORS["danger"])
        self.message.pack(anchor="w")
        buttons = tk.Frame(body, background=panel.BACKGROUND)
        buttons.pack(fill="x", pady=(self.px(4), 0))
        self.button(buttons, "저장", self.save, ACCENT, "#FFFFFF").pack(side="right")
        self.again = self.button(buttons, "다시 확인", self.check, "#3A3D46", panel.LABEL)
        self.again.configure(disabledforeground=panel.MUTED)
        self.again.pack(side="right", padx=(0, self.px(8)))

    def build_row(self, body: tk.Frame, provider: Provider) -> Row:
        service = SERVICES[provider.id]
        card = tk.Frame(
            body,
            background=panel.CARD,
            highlightbackground=panel.CARD_BORDER,
            highlightthickness=max(1, self.px(1)),
            padx=self.px(12),
            pady=self.px(10),
        )
        card.pack(fill="x", pady=(0, self.px(10)))
        header = tk.Frame(card, background=panel.CARD)
        header.pack(fill="x")

        settings = self.settings
        chosen = settings.services is not None and provider.id in settings.services
        chosen = chosen or provider.id in self.connecting  # 연결하는 동안 창을 다시 연 경우
        selected = tk.BooleanVar(self.window, chosen)
        box = self.checkbutton(
            header, provider.name, selected, provider.id, lambda: self.select(provider.id)
        )
        box.configure(font=self.font(14.5, "bold"), foreground=panel.TEXT)
        box.pack(side="left", padx=(0, self.px(20)))
        status = self.text(header, "", 12, panel.MUTED)
        status.pack(side="right")
        link = self.text(header, "설치 안내", 12, ACCENT, cursor="hand2", takefocus=True)
        for event in ("<Button-1>", "<Return>", "<space>"):
            # Return이 창 전체의 저장 동작으로 이어지지 않게 멈춘다.
            link.bind(event, lambda event: webbrowser.open(service.guide) and "break")
        connect = self.button(header, "", lambda: self.connect(provider.id), ACCENT, "#FFFFFF")
        connect.configure(font=self.font(12, "bold"), padx=self.px(10), pady=self.px(2))
        detail = self.text(card, "", 11.5, WARN_COLOR, justify="left", wraplength=self.px(400))

        plan_area = tk.Frame(card, background=panel.CARD)
        self.text(plan_area, "요금제", 11.5, panel.MUTED).grid(
            row=0, column=0, sticky="w", pady=(self.px(8), self.px(2))
        )
        row = Row(service, selected, status, detail, link, connect, plan_area)
        current = settings.plans.get(provider.id, AUTO)
        names = list(service.plans)
        if current and current not in names:
            names.append(current)  # 설정 파일에 직접 적은 이름도 유지한다
        for index, name in enumerate(names):
            row.plans[name] = tk.BooleanVar(self.window, name == current)
            button = self.checkbutton(
                plan_area,
                name or "자동 인식",
                row.plans[name],
                "plan",
                lambda name=name: self.select_plan(row, name),
            )
            button.grid(
                row=1 + index // PLANS_PER_ROW,
                column=index % PLANS_PER_ROW,
                sticky="w",
                padx=(0, self.px(14)),
                pady=self.px(2),
            )
            row.plan_buttons[name] = button
        if chosen:
            plan_area.pack(fill="x")
        return row

    def checkbutton(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.BooleanVar,
        image: str,
        command: Callable[[], None],
    ) -> tk.Checkbutton:
        """표준 체크박스라 Tab과 스페이스로도 고를 수 있다."""
        background = parent["background"]
        return tk.Checkbutton(
            parent,
            text=f" {text}",
            variable=variable,
            command=command,
            image=self.images[f"{image}_False"],
            selectimage=self.images[f"{image}_True"],
            compound="left",
            indicatoron=False,
            font=self.font(12),
            foreground=panel.LABEL,
            background=background,
            activebackground=background,
            activeforeground=panel.TEXT,
            selectcolor=background,
            borderwidth=0,
            relief="flat",
            offrelief="flat",
            overrelief="flat",
            highlightthickness=max(1, self.px(1)),
            highlightbackground=background,
            highlightcolor=ACCENT,
            cursor="hand2",
        )

    def button(
        self, parent: tk.Widget, text: str, command: Callable[[], None], background: str, color: str
    ) -> tk.Button:
        button = tk.Button(
            parent,
            text=text,
            command=command,
            font=self.font(12.5, "bold"),
            background=background,
            foreground=color,
            activebackground=background,
            activeforeground=color,
            relief="flat",
            borderwidth=0,
            padx=self.px(16),
            pady=self.px(6),
            cursor="hand2",
        )
        # 포커스가 있는 버튼에서는 Return이 저장이 아니라 그 버튼을 누르게 한다.
        button.bind("<Return>", lambda event: button.invoke() and "break" or "break")
        return button

    def place(self) -> None:
        window = self.window
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        x = (self.work.left + self.work.right - width) // 2
        # 서비스를 고르면 아래로 길어지므로 가운데보다 위에 둔다.
        y = self.work.top + max(0, self.work.bottom - self.work.top - height) // 5
        window.geometry(f"+{x}+{y}")
        dark = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(int(window.wm_frame(), 16)),
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark),
            ctypes.sizeof(dark),
        )
        window.deiconify()
        window.lift()
        window.focus_force()
        self.fit()

    def fit(self) -> None:
        """창이 길어져 저장 버튼이 작업 표시줄 아래로 숨으면 그만큼 위로 옮긴다."""
        window = self.window
        window.update_idletasks()
        x, y, top = window.winfo_x(), window.winfo_y(), window.winfo_rooty()
        work, _ = monitor_at(window.winfo_rootx() + window.winfo_reqwidth() // 2, top)
        hidden = top + window.winfo_reqheight() + self.px(2) - work.bottom
        if hidden > 0:
            window.geometry(f"+{x}+{max(work.top, y - hidden)}")

    # --- 선택 ---

    def select(self, service_id: str) -> None:
        self.touched = True
        self.message.configure(text="")
        self.show_plans(self.rows[service_id])

    def show_plans(self, row: Row) -> None:
        if row.selected.get():
            row.plan_area.pack(fill="x")
        else:
            row.plan_area.pack_forget()
        self.fit()

    def select_plan(self, row: Row, name: str) -> None:
        """요금제는 하나만 고를 수 있다. 자동 인식이 있으면 모두 끌 때 자동으로 돌아간다."""
        checked = row.plans[name].get()
        for other, variable in row.plans.items():
            variable.set(checked and other == name)
        if not checked and AUTO in row.plans:
            row.plans[AUTO].set(True)

    # --- 사용 가능 여부 확인 ---

    def check(self) -> None:
        self.check_id += 1  # 앞선 확인의 늦은 결과는 버린다
        self.checking.clear()
        for provider in self.providers:
            self.check_service(provider)

    def check_service(self, provider: Provider) -> None:
        """실제 수집과 같은 방법으로 확인해, 여기서 되면 위젯에서도 된다."""
        row = self.rows[provider.id]
        for widget in (row.connect, row.link, row.detail):
            widget.pack_forget()
        if provider.id in self.connecting:
            row.status.configure(text="진행 중...", foreground=panel.MUTED)
            self.show_detail(row, "새로 열린 창의 안내를 따르세요. 다시 시도하려면 그 창을 닫으세요.")
        else:
            self.checking.add(provider.id)
            self.again.configure(state="disabled")  # 누를 때마다 CLI가 겹쳐 실행되지 않게
            row.status.configure(text="확인 중...", foreground=panel.MUTED)
            threading.Thread(
                target=self.check_one, args=(self.check_id, provider), daemon=True
            ).start()

    def check_one(self, check_id: int, provider: Provider) -> None:
        self.on_tk(self.show_result, check_id, provider.fetch())

    def show_result(self, check_id: int, result: ProviderResult) -> None:
        if check_id != self.check_id or not self.window:
            return
        self.checking.discard(result.id)
        if not self.checking:
            self.again.configure(state="normal")
        row = self.rows[result.id]
        if result.status == "ok":
            row.status.configure(text="사용 가능", foreground=OK_COLOR)
            if result.plan and AUTO in row.plan_buttons:
                row.plan_buttons[AUTO].configure(text=f" 자동 인식 ({result.plan})")
            if not self.touched:
                row.selected.set(True)  # 처음이면 바로 쓸 수 있는 서비스를 미리 골라 둔다
                self.show_plans(row)
            return
        if result.status == "unsupported":
            row.status.configure(text="설치 필요", foreground=WARN_COLOR)
            row.connect.configure(text="설치하고 로그인")
            row.link.pack(side="right", padx=(0, self.px(10)))
            detail = (
                f"{row.service.note}버튼을 누르면 공식 프로그램({row.service.command})을 설치하고 "
                "브라우저에서 로그인합니다."
            )
        else:
            row.status.configure(text="확인 필요", foreground=WARN_COLOR)
            row.connect.configure(text="로그인")
            detail = f"{result.error}\n로그인하지 않았다면 로그인 버튼을 누르세요."
        row.connect.pack(side="right", padx=(0, self.px(10)))
        self.show_detail(row, detail)

    def show_detail(self, row: Row, text: str) -> None:
        row.detail.configure(text=text)
        row.plan_area.pack_forget()  # 안내가 요금제보다 위에 오도록 다시 쌓는다
        row.detail.pack(anchor="w", pady=(self.px(6), 0))
        self.show_plans(row)

    # --- 설치와 로그인 ---

    def connect(self, service_id: str) -> None:
        if service_id in self.connecting:
            return
        self.connecting.add(service_id)
        row = self.rows[service_id]
        row.selected.set(True)
        self.check_service(next(p for p in self.providers if p.id == service_id))
        threading.Thread(target=self.run_connect, args=(service_id,), daemon=True).start()

    def run_connect(self, service_id: str) -> None:
        try:
            services.connect_in_console(service_id)
        except OSError:
            log.exception("설치·로그인 창을 열지 못함")
        finally:
            self.on_tk(self.connected, service_id)

    def connected(self, service_id: str) -> None:
        self.connecting.discard(service_id)
        if self.window:
            self.check_service(next(p for p in self.providers if p.id == service_id))
        else:
            self.on_saved()  # 연결하는 동안 저장하고 닫았으면 바로 다시 수집한다


def checkbox(size: int, checked: bool) -> Image.Image:
    big = size * panel.SMOOTH
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    fill, outline = (ACCENT, ACCENT) if checked else ("#24262B", "#7A7E8A")
    draw.rounded_rectangle((0, 0, big - 1, big - 1), big * 0.24, fill, outline, round(big * 0.09))
    if checked:
        points = [(big * x, big * y) for x, y in ((0.25, 0.52), (0.43, 0.70), (0.76, 0.32))]
        draw.line(points, "#FFFFFF", round(big * 0.12), joint="curve")
    return image.resize((size, size), Image.Resampling.BOX)


def service_image(service_id: str, size: int, gap: int, checked: bool) -> Image.Image:
    """체크박스와 서비스 아이콘을 한 이미지로 붙여 어디를 눌러도 선택되게 한다."""
    image = Image.new("RGBA", (size * 2 + gap, size), (0, 0, 0, 0))
    image.paste(checkbox(size, checked), (0, 0))
    image.paste(panel.logo_image(service_id, size), (size + gap, 0))
    return image
