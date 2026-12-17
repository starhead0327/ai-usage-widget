"""사용량 패널을 이미지로 그린다. 좌표는 배율 100% 기준이고 그릴 때 배율을 곱한다."""

from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from display.summary import Card, Limit, Summary, percent, updated_text

WIDTH = 330
MARGIN = 14
CARD_PAD = 13
CARD_GAP = 10
HEADER_H = 62
CARD_HEADER_H = 44
GROUP_H = 24
LIMIT_H = 56
ERROR_H = 20
CARD_BOTTOM = 6
REFRESH_BOX = (WIDTH - 42, 16, WIDTH - 12, 46)
SMOOTH = 4  # 도형은 크게 그린 뒤 줄여 가장자리를 매끈하게 한다

BACKGROUND = "#24262B"
CARD = "#2F3239"
CARD_BORDER = "#3C3F48"
TRACK = "#4A4D56"
TEXT = "#F4F5F7"
LABEL = "#D9DBE0"
MUTED = "#A0A3AD"
LEVEL_COLORS = {"normal": "#4ADE80", "warning": "#FBBF24", "danger": "#FF6B6B", "unknown": MUTED}
PILLS = {
    "claude": ("#E8906F", "#583A32"),
    "chatgpt": ("#45C795", "#24483E"),
    "antigravity": ("#78A5FF", "#2C3D68"),
}
DEFAULT_PILL = (LABEL, "#454852")
# 각 회사의 로고. Claude와 ChatGPT는 공식 앱, Antigravity는 공식 사이트에서 가져왔다.
ASSETS = Path(__file__).resolve().parents[1] / "assets"
LOGO_SCALE = {"claude": 0.74, "chatgpt": 0.70, "antigravity": 0.78}  # 흰 바탕 안에서 마크 크기


def card_height(card: Card) -> int:
    groups = len({limit.group for limit in card.limits if limit.group})
    errors = len(card.error_lines)
    body = groups * GROUP_H + len(card.limits) * LIMIT_H + errors * ERROR_H
    return CARD_HEADER_H + body + CARD_BOTTOM


def panel_height(summary: Summary) -> int:
    cards = sum(card_height(card) + CARD_GAP for card in summary.cards)
    return HEADER_H + cards + MARGIN - (CARD_GAP if summary.cards else 0)


def render(
    summary: Summary, scale: float, refreshing: bool = False, hover: bool = False
) -> Image.Image:
    painter = Painter(WIDTH, panel_height(summary), scale)
    painter.text(MARGIN, 24, "AI 사용량", 15, "bold", TEXT)
    status = "갱신 중..." if refreshing else updated_text(summary)
    painter.text(MARGIN, 46, f"한도 대비 사용률 · {status}", 10.5, "regular", MUTED)
    if hover and not refreshing:
        painter.box(REFRESH_BOX, 8, "#3A3D46")
    center = (REFRESH_BOX[0] + REFRESH_BOX[2]) / 2
    painter.icon(center, 31, "\ue72c", 13, "#5E616B" if refreshing else LABEL)

    y = HEADER_H
    for card in summary.cards:
        height = card_height(card)
        draw_card(painter, card, y, height)
        y += height + CARD_GAP
    return painter.finish()


def draw_card(painter: "Painter", card: Card, y: float, height: float) -> None:
    left, right = MARGIN + CARD_PAD, WIDTH - MARGIN - CARD_PAD
    painter.box((MARGIN, y, WIDTH - MARGIN, y + height), 11, CARD, CARD_BORDER)

    middle = y + 23
    painter.logo(left, middle - 8.5, 17, card.id)
    x = left + 26
    painter.text(x, middle, card.name, 14.5, "bold", TEXT)
    if card.plan:
        x += painter.width(card.name, 14.5, "bold") + 8
        color, background = PILLS.get(card.id, DEFAULT_PILL)
        pill_w = painter.width(card.plan, 10, "bold") + 16
        painter.box((x, middle - 8.5, x + pill_w, middle + 8.5), 8.5, background)
        painter.text(x + 8, middle, card.plan, 10, "bold", color)
    painter.text(right, middle, card.age, 10, "regular", MUTED, anchor="r")

    y += CARD_HEADER_H
    group = None
    for limit in card.limits:
        if limit.group and limit.group != group:
            group = limit.group
            painter.text(left, y + 7, group.upper(), 9.5, "bold", MUTED, spacing=0.8)
            y += GROUP_H
        draw_limit(painter, limit, left, right, y)
        y += LIMIT_H
    for line in card.error_lines:
        line = painter.ellipsize(line, 10.5, right - left)
        painter.text(left, y + 6, line, 10.5, "regular", LEVEL_COLORS["danger"])
        y += ERROR_H


def draw_limit(painter: "Painter", limit: Limit, left: float, right: float, y: float) -> None:
    color = LEVEL_COLORS[limit.level]
    painter.text(left, y + 8, limit.label, 11.5, "semibold", LABEL)
    value = "-" if limit.pct is None else percent(limit.pct)
    painter.text(right, y + 7, value, 15.5, "bold", color, anchor="r")

    top, bar_h = y + 20, 7.5
    painter.box((left, top, right, top + bar_h), bar_h / 2, TRACK)
    if limit.pct:
        # 작은 값도 둥근 막대로 보이도록 최소 너비를 둔다.
        width = max(bar_h * 0.75, (right - left) * min(limit.pct, 100) / 100)
        painter.box((left, top, left + width, top + bar_h), min(bar_h, width) / 2, color)

    x = left
    if limit.reached:
        painter.text(x, y + 38, "한도 도달", 10.5, "semibold", color)
        x += painter.width("한도 도달", 10.5, "semibold")
        painter.text(x, y + 38, " · ", 10.5, "regular", MUTED)
        x += painter.width(" · ", 10.5, "regular")
    painter.text(x, y + 38, limit.reset_text, 10.5, "regular", MUTED)


class Painter:
    """도형은 확대한 바탕에, 글자는 최종 크기에 그린다. 글자는 마지막에 한꺼번에 얹는다."""

    def __init__(self, width: float, height: float, scale: float) -> None:
        self.scale = scale
        self.size = (round(width * scale), round(height * scale))
        big = (self.size[0] * SMOOTH, self.size[1] * SMOOTH)
        self.shapes = Image.new("RGB", big, BACKGROUND)
        self.draw = ImageDraw.Draw(self.shapes)
        self.later = []

    def finish(self) -> Image.Image:
        image = self.shapes.resize(self.size, Image.Resampling.BOX)
        draw = ImageDraw.Draw(image)
        for action in self.later:
            action(image, draw)
        return image

    def box(self, box: tuple, radius: float, fill: str, outline: str | None = None) -> None:
        k = self.scale * SMOOTH
        x0, y0, x1, y1 = (round(v * k) for v in box)
        self.draw.rounded_rectangle(
            (x0, y0, x1 - 1, y1 - 1), radius * k, fill, outline, width=round(k) if outline else 0
        )

    def logo(self, x: float, y: float, size: float, name: str) -> None:
        logo = logo_image(name, round(size * self.scale))
        at = (round(x * self.scale), round(y * self.scale))
        self.later.append(lambda image, draw: image.paste(logo, at, logo))

    def icon(self, x: float, y: float, glyph: str, size: float, color: str) -> None:
        font = icon_font(round(size * self.scale))
        at = (x * self.scale, y * self.scale)
        self.later.append(lambda image, draw: draw.text(at, glyph, color, font, anchor="mm"))

    def text(
        self,
        x: float,
        y: float,
        text: str,
        size: float,
        weight: str,
        color: str,
        anchor: str = "l",
        spacing: float = 0,
    ) -> None:
        font = text_font(round(size * self.scale), weight)
        # 글자 종류와 상관없이 같은 높이에 놓이도록 대문자 높이를 기준으로 세로 가운데를 맞춘다.
        _, top, _, bottom = font.getbbox("H", anchor="ls")
        baseline = y * self.scale - (top + bottom) / 2
        pieces = [(x * self.scale, text)]
        if spacing:
            pieces, at = [], x * self.scale
            for char in text:
                pieces.append((at, char))
                at += font.getlength(char) + spacing * self.scale
        for at, piece in pieces:
            self.later.append(
                lambda image, draw, at=at, piece=piece: draw.text(
                    (at, baseline), piece, color, font, anchor=f"{anchor}s"
                )
            )

    def width(self, text: str, size: float, weight: str) -> float:
        return text_font(round(size * self.scale), weight).getlength(text) / self.scale

    def ellipsize(self, text: str, size: float, limit: float) -> str:
        if self.width(text, size, "regular") <= limit:
            return text
        while text and self.width(text + "…", size, "regular") > limit:
            text = text[:-1]
        return text.rstrip() + "…"


@cache
@cache
def logo_image(name: str, size: int) -> Image.Image:
    """흰 둥근 사각형 위에 서비스 로고를 올린다. 로고 파일이 없으면 첫 글자를 쓴다."""
    big = size * SMOOTH
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, big - 1, big - 1), big * 0.24, "#FFFFFF")
    try:
        mark = Image.open(ASSETS / f"{name}.png").convert("RGBA")
    except OSError:
        font = text_font(round(big * 0.72), "bold")
        left, top, right, bottom = draw.textbbox((0, 0), name[:1].upper(), font=font)
        draw.text(((big - left - right) / 2, (big - top - bottom) / 2), name[:1].upper(), "#1B1D21", font)
    else:
        side = round(big * LOGO_SCALE.get(name, 0.72))
        mark = mark.resize((side, side), Image.Resampling.LANCZOS)
        image.alpha_composite(mark, ((big - side) // 2, (big - side) // 2))
    return image.resize((size, size), Image.Resampling.LANCZOS)


@cache
def text_font(size: int, weight: str) -> ImageFont.ImageFont:
    try:
        font = ImageFont.truetype("NotoSansKR-VF.ttf", size)
        font.set_variation_by_axes([{"regular": 400, "semibold": 600, "bold": 700}[weight]])
        return font
    except OSError:
        pass
    try:
        return ImageFont.truetype("malgunbd.ttf" if weight == "bold" else "malgun.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


@cache
def icon_font(size: int) -> ImageFont.ImageFont:
    for name in ("SegoeIcons.ttf", "segmdl2.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)
