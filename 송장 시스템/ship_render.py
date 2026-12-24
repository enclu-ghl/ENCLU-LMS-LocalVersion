"""송장 라벨 그리기와 여러 장 나누기 (AX-20261029-01 1단계).

처음부터 흑백("1")으로 그린다. 상품은 말없이 빠뜨리지 않고, 넘치면 다음 장으로 넘긴다.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Iterator

from PIL import Image, ImageDraw, ImageFont

from ship_barcode import draw_barcode
from ship_model import LabelData, LabelItem, item_mark, split_location

# ── 시험 출력 후 조정할 값 (mm, 90×60 기준. 다른 용지는 scale을 곱한다) ──
DONG_MM = 3.6
SERVICE_MM = 2.9
LOCATION_MM = 3.2
QTY_MM = 3.2
NAME_MM = 2.6
SMALL_MM = 2.4
REPRINT_MM = 2.5
BARCODE_H_MM = 12.0        # 높이만 배율 적용, 막대 폭은 적용하지 않음
LOC_COL_MM = 6.5
QTY_COL_MM = 8.0
CELL_PAD_MM = 0.6
LINE_SPACING = 1.25
MIN_SHRINK = 0.6           # 칸보다 넓은 한 줄은 이 비율까지 글자를 줄인다
HEADER_MIN_MM = 22.0       # 바코드 오른쪽 배송·주문·브랜드 자리의 최소 폭
HEADER_LINES_MM = (DONG_MM, SMALL_MM, SMALL_MM, SMALL_MM, REPRINT_MM)
MARK_MM = 2.2              # 상품명 앞 '샘플'·'사은품' 상자 글자
NAME_MAX_LINES = 6         # 이보다 긴 이름만 가운데를 줄인다 (실측 최대 55자는 모두 들어감)
NAME_TAIL_CHARS = 20
UNKNOWN_BOX = "박스 확인"
_WORD = re.compile(r"[0-9A-Za-z.]")
_BRACKET = re.compile(r"\([^()]{1,10}\)|\[[^\[\]]{1,10}\]")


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
    rows: tuple[tuple[LabelItem, tuple[str, ...]], ...]     # (상품, 상품명 줄들)


def mm_px(mm: float, dpi: int) -> int:
    return round(mm * dpi / 25.4)


@lru_cache(maxsize=256)
def _font(px: int, bold: bool) -> ImageFont.FreeTypeFont:
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    return ImageFont.truetype(os.path.join(folder, "malgunbd.ttf" if bold else "malgun.ttf"), px)


def name_font(dpi: int, scale: float = 1.0) -> ImageFont.FreeTypeFont:
    return _font(mm_px(NAME_MM * scale, dpi), False)


def small_font(dpi: int, scale: float = 1.0, shrink: bool = False) -> ImageFont.FreeTypeFont:
    px = mm_px(SMALL_MM * scale, dpi)
    return _font(max(8, round(px * MIN_SHRINK)) if shrink else px, False)


def _clean(text: object) -> str:
    return " ".join(str(text).split())


def _keep_bracket(text: str, cut: int) -> int:
    """짧은 괄호 안에서 줄이 바뀌면 여는 괄호 앞으로 당긴다. 긴 괄호는 닫는 괄호만 혼자 넘어가지 않게 한다."""
    if cut >= len(text):
        return cut
    for m in _BRACKET.finditer(text):
        if 0 < m.start() < cut < m.end():
            return m.start()
    if text[cut] not in ")]" or cut < 2:
        return cut
    back = cut - 1
    while back > 0 and _WORD.match(text[back]) and _WORD.match(text[back - 1]):
        back -= 1
    return back or cut


def _wrap(text: str, font, max_px: int) -> list[str]:
    """글자 단위로 줄을 바꾼다. 영문·숫자 묶음(100ml)과 짧은 괄호(100매)는 한 줄에 들어가면 나누지 않는다."""
    lines: list[str] = []
    while text:
        cut = len(text)
        while cut > 1 and font.getlength(text[:cut]) > max_px:
            cut -= 1
        if cut < len(text) and _WORD.match(text[cut]):
            start = cut
            while start > 0 and _WORD.match(text[start - 1]):
                start -= 1
            cut = start or cut
        cut = _keep_bracket(text, cut)
        lines.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    return lines


def fit_name(name: str, font, max_px: int) -> tuple[str, ...]:
    """이름 전체를 찍는다. NAME_MAX_LINES를 넘을 때만 가운데를 …로 줄여 뒤쪽 용량·옵션을 남긴다."""
    text = _clean(name) or "상품명 없음"
    lines = _wrap(text, font, max_px)
    if len(lines) <= NAME_MAX_LINES:
        return tuple(lines)
    tail = text[-NAME_TAIL_CHARS:].lstrip()
    for head in range(len("".join(lines[:NAME_MAX_LINES])), 0, -1):
        lines = _wrap(text[:head].rstrip() + "…" + tail, font, max_px)
        if len(lines) <= NAME_MAX_LINES:
            break
    return tuple(lines)


def _cut_end(text: str, font, max_px: int) -> str:
    """머리글·바닥글 한 줄용: 넘치면 끝을 …로 줄인다."""
    while text and font.getlength(text.rstrip() + "…") > max_px:
        text = text[:-1]
    return text.rstrip() + "…"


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
    head_right = sum(round(px(mm) * LINE_SPACING) for mm in HEADER_LINES_MM)
    return _Layout(
        width, height, margin, pad, loc_w, qty_w,
        name_w=width - 2 * margin - 4 * loc_w - qty_w - 2 * pad - 2,
        barcode_h=px(BARCODE_H_MM),
        head_h=max(px(BARCODE_H_MM) + line + pad, head_right + 1),
        col_head_h=line, foot_h=line + pad,
        name_line=round(px(NAME_MM) * LINE_SPACING),
        min_row=round(px(LOCATION_MM) * LINE_SPACING) + pad)


def _mark_w(mark: str, dpi: int, fmt: LabelFormat) -> int:
    """표식 상자의 폭 (표식이 없으면 0)."""
    if not mark:
        return 0
    return round(_font(mm_px(MARK_MM * fmt.scale, dpi), True).getlength(mark)) + 2 * _layout(dpi, fmt).pad


def paginate(data: LabelData, dpi: int, fmt: LabelFormat = FORMATS["90x60"]) -> list[Page]:
    if not data.items:
        raise ValueError("상품이 없는 송장은 출력할 수 없습니다.")
    lay, font = _layout(dpi, fmt), name_font(dpi, fmt.scale)
    pages: list[list] = [[]]
    used = 0
    for item in data.items:
        mark, name = item_mark(item)
        lines = fit_name(name, font, lay.name_w - (_mark_w(mark, dpi, fmt) + lay.pad if mark else 0))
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
    """배송, 주문(여러 건이면 외 n건), 장바구니, 브랜드·마켓, 재출력. 재출력은 있으면 항상 마지막."""
    more = f" 외 {data.order_count - 1}건" if data.order_count > 1 else ""
    texts = [f"{data.service} · {data.region}", f"주문 {data.order_no}{more}"]
    if data.cart_no:
        texts.append(f"장바구니 {data.cart_no}")
    texts.append(f"{data.brand} · {data.market}")
    if data.reprint_count:
        texts.append(f"재출력 {data.reprint_count}회")
    return texts


def fit_cart(text: str, font, room: int) -> str:
    """장바구니번호가 길어 글자가 너무 작아지면(80% 미만) 앞말을 빼고 번호만 크게 찍는다."""
    return text if font.getlength(text) * 0.8 <= room else text.split(" ", 1)[-1]


def header_room(data: LabelData, dpi: int, fmt: LabelFormat, dots: int | None = None) -> int:
    """바코드 오른쪽 머리글이 쓸 수 있는 폭."""
    lay = _layout(dpi, fmt)
    return lay.width - 2 * lay.margin - 1 - draw_barcode(data.tracking_no, dpi, lay.barcode_h, dots).width


def footer_texts(data: LabelData, page: Page) -> tuple[str, str, str]:
    """(종류·총수량, 장수, 날짜·출력 번호). 장수는 여러 장일 때만, 출력 번호는 이어 뽑기용(한 건씩 뽑으면 0이라 안 찍음)."""
    pages = ""
    if page.count > 1:
        pages = f"{page.index}/{page.count}장" + (" · 다음 장 있음" if page.index < page.count else "")
    return (f"{len(data.items)}종·총 {sum(i.qty for i in data.items)}개", pages,
            f"{data.date} · 출력 No.{data.seq}" if data.seq else data.date)


def _put(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, px: int,
         bold: bool = False, align: str = "left", fill: int = 0) -> None:
    """상자 세로 가운데에 한 줄. 넓으면 들어갈 때까지 줄이고, 그래도 넘치면 …로 자른다."""
    x0, y0, x1, y1 = box
    text, room = _clean(text), x1 - x0
    font = _font(px, bold)
    smallest = max(8, round(px * MIN_SHRINK))
    while px > smallest and font.getlength(text) > room:
        px -= 1
        font = _font(px, bold)
    if font.getlength(text) > room:
        text = _cut_end(text, font, room)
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
    texts, tx = header_texts(data), left + bar.width
    under = (left, top + lay.barcode_h, left + bar.width, top + lay.head_h - pad)
    if data.box:                                             # 오른쪽 위를 박스 이름에 내주고 배송은 바코드 아래로 옮긴다
        half = left + round(bar.width * 0.52)
        _put(draw, (left + 3 * pad, under[1], half, under[3]), data.tracking_no, small, bold=True)
        _put(draw, (half + pad, under[1], under[2] - 3 * pad, under[3]), texts[0], small, bold=True, align="right")
    else:
        _put(draw, under, data.tracking_no, small, bold=True, align="center")
    reprint_at = len(texts) - 1 if data.reprint_count else -1
    y = top
    for i, text in enumerate(texts):
        size = px(DONG_MM if i == 0 else REPRINT_MM if i == reprint_at else SMALL_MM)
        h = round(size * LINE_SPACING)
        if i == reprint_at:                                           # 재출력은 검은 바탕에 흰 글자
            draw.rectangle((tx, y, right, y + h), fill=0)
            _put(draw, (tx + pad, y, right - pad, y + h), text, size, bold=True, align="center", fill=1)
        elif i == 0:                                         # 왼쪽에 동(크게), 이어서 배송
            sx = tx
            if data.dong:
                room = round((right - tx) * 0.35)
                _put(draw, (tx, y, tx + room, y + h), data.dong, size, bold=True)
                sx = tx + min(room, round(_font(size, True).getlength(_clean(data.dong)))) + 3 * pad
            if data.box:
                known = data.box != UNKNOWN_BOX              # 모르는 박스는 검은 바탕으로 눈에 띄게
                if not known:
                    draw.rectangle((sx, y, right, y + h), fill=0)
                _put(draw, (sx + (0 if known else pad), y, right, y + h), data.box, size, bold=True, align="left" if known else "center", fill=int(not known))
            else:
                _put(draw, (sx, y, right, y + h), text, px(SERVICE_MM), bold=True)
        else:
            if text.startswith("장바구니 "):
                text = fit_cart(text, small_font(dpi, fmt.scale), right - tx)
            _put(draw, (tx, y, right, y + h), text, size)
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
        mark, nx = item_mark(item)[0], cols[4] + pad
        if mark:                                             # 이름 앞 테두리 상자 (수량 강조와 겹치지 않게 흰 바탕)
            w, half = _mark_w(mark, dpi, fmt), lay.name_line // 2
            draw.rectangle((nx, y + h // 2 - half + 1, nx + w, y + h // 2 + half - 1), outline=0,
                           width=max(1, mm_px(0.2, dpi)))
            _put(draw, (nx, y + h // 2 - half, nx + w + 1, y + h // 2 + half), mark,
                 px(MARK_MM), bold=True, align="center")
            nx += w + pad
        ty = y + (h - len(lines) * lay.name_line) // 2
        for line in lines:
            draw.text((nx, ty + lay.name_line // 2), line,
                      font=name_font(dpi, fmt.scale), fill=0, anchor="lm")
            ty += lay.name_line
        many = item.qty > 1                                  # 2개 이상은 검은 바탕에 흰 숫자
        if many:
            draw.rectangle((cols[5], y, right, y + h), fill=0)
        _put(draw, (cols[5] + pad, y, right - pad, y + h), str(item.qty), px(QTY_MM), bold=True,
             align="center", fill=int(many))
        y += h
    draw.line((left, y, right, y), fill=0)
    for x in (left, cols[4], cols[5], right):
        draw.line((x, y0, x, y), fill=0)

    # 바닥글
    widths, x = (0.24, 0.35, 0.41), float(left)
    for text, w, align in zip(footer_texts(data, page), widths, ("left", "center", "right")):
        x1 = x + (right - left) * w
        _put(draw, (round(x), bottom - lay.foot_h + pad, round(x1), bottom), text, small,
             bold=align == "center", align=align)
        x = x1
    return img


def render(data: LabelData, dpi: int, fmt: LabelFormat = FORMATS["90x60"],
           dots: int | None = None) -> list[Image.Image]:
    return [_draw_page(data, page, dpi, fmt, dots) for page in paginate(data, dpi, fmt)]


def render_separator(dong: str, brand: str, count: str, dpi: int, fmt: LabelFormat = FORMATS["90x60"]) -> Image.Image:
    """동·브랜드가 바뀔 때 넣는 구분지. 송장으로 스캔되지 않도록 바코드를 넣지 않는다."""
    lay = _layout(dpi, fmt)
    w, h = lay.width, mm_px(fmt.cell_mm[1], dpi)
    img = Image.new("1", (w, h), 1)
    draw = ImageDraw.Draw(img)
    m, third = lay.margin, h // 3
    draw.rectangle((m, m, w - m - 1, m + third), fill=0)
    big = mm_px(10 * fmt.scale, dpi)
    _put(draw, (2 * m, m, w - 2 * m, m + third), dong, big, bold=True, align="center", fill=1)
    _put(draw, (2 * m, m + third, w - 2 * m, h - third), brand, mm_px(7 * fmt.scale, dpi), bold=True, align="center")
    _put(draw, (2 * m, h - third, w - 2 * m, h - m), count, mm_px(6 * fmt.scale, dpi), align="center")
    return img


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