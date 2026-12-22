"""송장 라벨 그리기와 여러 장 나누기 (AX-20261029-01 1단계).

처음부터 흑백("1")으로 그린다. 상품은 말없이 빠뜨리지 않고, 넘치면 다음 장으로 넘긴다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Iterator

from PIL import Image, ImageDraw, ImageFont

from ship_barcode import draw_barcode
from ship_model import LabelData, LabelItem, split_location

# ── 시험 출력 후 조정할 값 (mm, 90×60 기준. 다른 용지는 scale을 곱한다) ──
SERVICE_MM = 4.0
LOCATION_MM = 3.2
QTY_MM = 3.2
NAME_MM = 2.6
SMALL_MM = 2.4
REPRINT_MM = 2.8
BARCODE_H_MM = 12.0        # 높이만 배율 적용, 막대 폭은 적용하지 않음
LOC_COL_MM = 6.5
QTY_COL_MM = 8.0
CELL_PAD_MM = 0.6
LINE_SPACING = 1.25
HEADER_MIN_MM = 22.0       # 바코드 오른쪽 배송·주문·브랜드 자리의 최소 폭
GIFT_MARK = "[사은품] "


@dataclass(frozen=True)
class LabelFormat:
    key: str
    cell_mm: tuple[float, float]
    paper_mm: tuple[float, float]
    cols: int
    row_mm: tuple[float, ...]
    scale: float
    margin_mm: float


# A4 8칸의 줄 높이(80·68.5·68.5·80)는 눈대중 — 실측 후 row_mm과 cell_mm만 고친다.
FORMATS = {f.key: f for f in (
    LabelFormat("90x60", (90, 60), (90, 60), 1, (60,), 1.0, 2),
    LabelFormat("100x80", (100, 80), (100, 80), 1, (80,), 1.1, 2),
    LabelFormat("100x150", (100, 150), (100, 150), 1, (150,), 1.3, 2),
    LabelFormat("a4-8", (105, 68.5), (210, 297), 2, (80, 68.5, 68.5, 80), 1.1, 4),
    LabelFormat("a4-4", (105, 148.5), (210, 297), 2, (148.5, 148.5), 1.3, 4),
)}


@dataclass(frozen=True)
class Page:
    index: int
    count: int
    rows: tuple[tuple[LabelItem, tuple[str, ...]], ...]     # (상품, 상품명 1~2줄)


def mm_px(mm: float, dpi: int) -> int:
    return round(mm * dpi / 25.4)


@lru_cache(maxsize=256)
def _font(px: int, bold: bool) -> ImageFont.FreeTypeFont:
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    return ImageFont.truetype(os.path.join(folder, "malgunbd.ttf" if bold else "malgun.ttf"), px)


def name_font(dpi: int, scale: float = 1.0) -> ImageFont.FreeTypeFont:
    return _font(mm_px(NAME_MM * scale, dpi), False)


def _clean(text: object) -> str:
    return " ".join(str(text).split())


def fit_name(name: str, font, max_px: int, max_lines: int = 2) -> tuple[str, ...]:
    """글자 단위로 줄을 바꾸고, 마지막 줄도 넘치면 …로 줄인다."""
    rest = _clean(name) or "상품명 없음"
    lines: list[str] = []
    while rest:
        cut = len(rest)
        while cut > 1 and font.getlength(rest[:cut]) > max_px:
            cut -= 1
        if len(lines) == max_lines - 1 and cut < len(rest):
            while cut > 0 and font.getlength(rest[:cut].rstrip() + "…") > max_px:
                cut -= 1
            lines.append(rest[:cut].rstrip() + "…")
            break
        lines.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return tuple(lines)


@dataclass(frozen=True)
class _Layout:
    width: int
    height: int
    margin: int
    pad: int
    loc_w: int
    qty_w: int
    name_w: int
    barcode_h: int
    head_h: int
    col_head_h: int
    foot_h: int
    name_line: int
    min_row: int

    @property
    def body_h(self) -> int:       # 상품 줄이 쓸 수 있는 높이 (아래 테두리 1줄 제외)
        return self.height - 2 * self.margin - self.head_h - self.col_head_h - self.foot_h - 1

    def row_h(self, lines: int) -> int:
        return max(self.min_row, lines * self.name_line + 2 * self.pad)


@lru_cache(maxsize=64)
def _layout(dpi: int, fmt: LabelFormat) -> _Layout:
    def px(mm: float) -> int:
        return mm_px(mm * fmt.scale, dpi)
    width, height = mm_px(fmt.cell_mm[0], dpi), mm_px(fmt.cell_mm[1], dpi)
    margin, pad = mm_px(fmt.margin_mm, dpi), px(CELL_PAD_MM)
    loc_w, qty_w = px(LOC_COL_MM), px(QTY_COL_MM)
    line = round(px(SMALL_MM) * LINE_SPACING)
    return _Layout(
        width, height, margin, pad, loc_w, qty_w,
        name_w=width - 2 * margin - 4 * loc_w - qty_w - 2 * pad - 2,
        barcode_h=px(BARCODE_H_MM),
        head_h=px(BARCODE_H_MM) + line + pad,
        col_head_h=line, foot_h=line + pad,
        name_line=round(px(NAME_MM) * LINE_SPACING),
        min_row=round(px(LOCATION_MM) * LINE_SPACING) + pad)


def paginate(data: LabelData, dpi: int, fmt: LabelFormat = FORMATS["90x60"]) -> list[Page]:
    if not data.items:
        raise ValueError("상품이 없는 송장은 출력할 수 없습니다.")
    lay, font = _layout(dpi, fmt), name_font(dpi, fmt.scale)
    pages: list[list] = [[]]
    used = 0
    for item in data.items:
        lines = fit_name((GIFT_MARK if item.is_gift else "") + item.name, font, lay.name_w)
        height = lay.row_h(len(lines))
        if height > lay.body_h:
            raise ValueError(f"상품 한 줄이 용지({fmt.key})보다 큽니다.")
        if pages[-1] and used + height > lay.body_h:
            pages.append([])
            used = 0
        pages[-1].append((item, lines))
        used += height
    return [Page(i, len(pages), tuple(rows)) for i, rows in enumerate(pages, 1)]


def header_texts(data: LabelData) -> list[str]:
    texts = [f"{data.service} · {data.region}", f"주문 {data.order_no}", f"{data.brand} · {data.market}"]
    if data.reprint_count:
        texts.append(f"재출력 {data.reprint_count}회")
    return texts


def footer_texts(data: LabelData, page: Page) -> tuple[str, str, str, str]:
    more = " · 다음 장 있음" if page.index < page.count else ""
    return (f"{len(data.items)}종·총 {sum(i.qty for i in data.items)}개",
            f"{data.seq}/{data.total}", f"{page.index}/{page.count}장{more}", data.date)


def _put(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, px: int,
         bold: bool = False, align: str = "left", fill: int = 0) -> None:
    """상자 세로 가운데에 한 줄. 넓으면 들어갈 때까지 줄이고, 그래도 넘치면 …로 자른다."""
    x0, y0, x1, y1 = box
    text, room = _clean(text), x1 - x0
    font = _font(px, bold)
    smallest = max(8, round(px * 0.6))
    while px > smallest and font.getlength(text) > room:
        px -= 1
        font = _font(px, bold)
    if font.getlength(text) > room:
        text = fit_name(text, font, room, 1)[0]
    x, anchor = {"left": (x0, "lm"), "center": ((x0 + x1) // 2, "mm"), "right": (x1, "rm")}[align]
    draw.text((x, (y0 + y1) // 2), text, font=font, fill=fill, anchor=anchor)


def _draw_page(data: LabelData, page: Page, dpi: int, fmt: LabelFormat, dots: int | None) -> Image.Image:
    lay = _layout(dpi, fmt)

    def px(mm: float) -> int:
        return mm_px(mm * fmt.scale, dpi)
    img = Image.new("1", (lay.width, lay.height), 1)
    draw = ImageDraw.Draw(img)
    left, right = lay.margin, lay.width - lay.margin - 1      # 그릴 수 있는 마지막 점까지
    top, bottom = lay.margin, lay.height - lay.margin - 1
    small, pad = px(SMALL_MM), lay.pad

    # 머리: 왼쪽 바코드 + 번호, 오른쪽 배송·주문·브랜드
    bar = draw_barcode(data.tracking_no, dpi, lay.barcode_h, dots)
    if right - left - bar.width < px(HEADER_MIN_MM):
        raise ValueError(f"막대 폭이 넓어 용지({fmt.key}, {dpi}dpi)에 주문 정보를 넣을 자리가 없습니다.")
    img.paste(bar, (left, top))
    _put(draw, (left, top + lay.barcode_h, left + bar.width, top + lay.head_h - pad),
         data.tracking_no, small, bold=True, align="center")
    texts, tx = header_texts(data), left + bar.width
    sizes = [px(SERVICE_MM), small, small, px(REPRINT_MM)]
    y = top
    for i, (text, size) in enumerate(zip(texts, sizes)):
        h = round(size * LINE_SPACING)
        if i == 3:                                           # 재출력은 검은 바탕에 흰 글자
            draw.rectangle((tx, y, right, y + h), fill=0)
            _put(draw, (tx + pad, y, right - pad, y + h), text, size, bold=True, align="center", fill=1)
        else:
            _put(draw, (tx, y, right, y + h), text, size, bold=i == 0)
        y += h

    # 표
    y0 = top + lay.head_h
    cols = [left + i * lay.loc_w for i in range(5)] + [right - lay.qty_w, right]
    for i, title in enumerate(("1", "2", "3", "4", "상품명", "수량")):
        _put(draw, (cols[i], y0, cols[i + 1], y0 + lay.col_head_h), title, small, align="center")
    y = y0 + lay.col_head_h
    draw.line((left, y0, right, y0), fill=0)
    for item, lines in page.rows:
        h = lay.row_h(len(lines))
        draw.line((left, y, right, y), fill=0)
        parts = split_location(item.location)
        if len(parts) == 1:
            _put(draw, (left + pad, y, cols[4] - pad, y + h), parts[0], px(LOCATION_MM), bold=True)
        else:
            for i in range(1, 4):
                draw.line((cols[i], y, cols[i], y + h), fill=0)
            for i, part in enumerate(parts):
                _put(draw, (cols[i] + 1, y, cols[i + 1], y + h), part, px(LOCATION_MM), bold=True,
                     align="center")
        ty = y + (h - len(lines) * lay.name_line) // 2
        for line in lines:
            draw.text((cols[4] + pad, ty + lay.name_line // 2), line,
                      font=name_font(dpi, fmt.scale), fill=0, anchor="lm")
            ty += lay.name_line
        _put(draw, (cols[5] + 1, y, right, y + h), str(item.qty), px(QTY_MM), bold=True, align="center")
        y += h
    draw.line((left, y, right, y), fill=0)
    for x in (left, cols[4], cols[5], right):
        draw.line((x, y0, x, y), fill=0)

    # 바닥글
    widths, x = (0.26, 0.17, 0.34, 0.23), float(left)
    for text, w, align in zip(footer_texts(data, page), widths, ("left", "center", "center", "right")):
        x1 = x + (right - left) * w
        _put(draw, (round(x), bottom - lay.foot_h + pad, round(x1), bottom), text, small, align=align)
        x = x1
    return img


def render(data: LabelData, dpi: int, fmt: LabelFormat = FORMATS["90x60"],
           dots: int | None = None) -> list[Image.Image]:
    return [_draw_page(data, page, dpi, fmt, dots) for page in paginate(data, dpi, fmt)]


def compose(cells: Iterable[Image.Image], dpi: int, fmt: LabelFormat) -> Iterator[Image.Image]:
    """칸 이미지를 용지 한 장씩으로 모은다. 왼쪽 위부터 오른쪽, 다음 줄 순서."""
    if fmt.cols * len(fmt.row_mm) == 1:
        yield from cells
        return
    spots = []
    y_mm = 0.0
    for row in fmt.row_mm:
        for col in range(fmt.cols):
            spots.append((mm_px(col * fmt.paper_mm[0] / fmt.cols, dpi),
                          mm_px(y_mm + (row - fmt.cell_mm[1]) / 2, dpi)))
        y_mm += row
    size = (mm_px(fmt.paper_mm[0], dpi), mm_px(fmt.paper_mm[1], dpi))
    sheet, n = None, 0
    for cell in cells:
        if sheet is None:
            sheet = Image.new("1", size, 1)
        sheet.paste(cell, spots[n])
        n += 1
        if n == len(spots):
            yield sheet
            sheet, n = None, 0
    if sheet is not None:
        yield sheet