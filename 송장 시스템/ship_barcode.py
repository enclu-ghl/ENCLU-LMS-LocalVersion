"""CODE128 바코드 (AX-20261029-01 1단계). 막대 폭은 항상 프린터 점의 정수배."""
from __future__ import annotations

from PIL import Image, ImageDraw

from ship_model import is_valid_tracking

START_B, CODE_C, STOP = 104, 99, 106
QUIET_MODULES = 10
MIN_DOTS = 2

# CODE128 표준 막대·빈칸 폭 107개 (값 0~106)
_WIDTHS = """
212222 222122 222221 121223 121322 131222 122213 122312 132212 221213
221312 231212 112232 122132 122231 113222 123122 123221 223211 221132
221231 213212 223112 312131 311222 321122 321221 312212 322112 322211
212123 212321 232121 111323 131123 131321 112313 132113 132311 211313
231113 231311 112133 112331 132131 113123 113321 133121 313121 211331
231131 213113 213311 213131 311123 311321 331121 312113 312311 332111
314111 221411 431111 111224 111422 121124 121421 141122 141221 112214
112412 122114 122411 142112 142211 241211 221114 413111 241112 134111
111242 121142 121241 114212 124112 124211 411212 421112 421211 212141
214121 412121 111143 111341 131141 114113 114311 411113 411311 113141
114131 311141 411131 211412 211214 211232 2331112
""".split()
if len(_WIDTHS) != 107 or len(set(_WIDTHS)) != 107 or any(
        sum(map(int, w)) != (13 if i == STOP else 11) for i, w in enumerate(_WIDTHS)):
    raise RuntimeError("CODE128 막대 폭 표가 손상되었습니다.")


def code128_values(tracking_no: str) -> list[int]:
    """시작 B → K → 첫 숫자 → C 전환 → 나머지 12자리 두 자리씩 → 검사값 → 끝."""
    if not is_valid_tracking(tracking_no):
        raise ValueError(f"송장번호 형식이 아닙니다: {tracking_no!r}")
    values = [START_B, ord(tracking_no[0]) - 32, ord(tracking_no[1]) - 32, CODE_C]
    values += [int(tracking_no[i:i + 2]) for i in range(2, 14, 2)]
    check = (values[0] + sum(i * v for i, v in enumerate(values))) % 103
    return values + [check, STOP]


def module_dots(dpi: int) -> int:
    return max(MIN_DOTS, int(0.38 * dpi / 25.4))


def draw_barcode(tracking_no: str, dpi: int, height_px: int, dots: int | None = None) -> Image.Image:
    dots = module_dots(dpi) if dots is None else dots
    if dots < MIN_DOTS:
        raise ValueError(f"막대 폭은 {MIN_DOTS}점 이상이어야 합니다: {dots}")
    pattern = "".join(_WIDTHS[v] for v in code128_values(tracking_no))
    total = sum(map(int, pattern)) + 2 * QUIET_MODULES
    img = Image.new("1", (total * dots, height_px), 1)
    draw = ImageDraw.Draw(img)
    x = QUIET_MODULES * dots
    for i, w in enumerate(pattern):
        width = int(w) * dots
        if i % 2 == 0:
            draw.rectangle((x, 0, x + width - 1, height_px - 1), fill=0)
        x += width
    return img