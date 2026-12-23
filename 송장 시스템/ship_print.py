"""Windows 프린터로 라벨 이미지 보내기 (AX-20261029-01 1단계).

용지 크기는 이번 출력에만 지정하고 프린터 기본 설정은 바꾸지 않는다.
이미지는 늘리거나 줄이지 않고 점 대 점으로 보낸다(바코드 막대 폭 유지).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from PIL import Image


class PrintError(Exception):
    pass


@dataclass(frozen=True)
class PrinterInfo:
    name: str
    dpi: int
    printable_px: tuple[int, int]
    offset_px: tuple[int, int] = (0, 0)      # 종이 왼쪽·위에서 못 찍는 폭


def _win32():
    try:
        import win32con
        import win32gui
        import win32print
    except ImportError as e:
        raise PrintError("pywin32가 없습니다. 'py -3 -m pip install pywin32'로 설치하세요.") from e
    return win32con, win32gui, win32print


def list_printers() -> list[str]:
    _, _, wp = _win32()
    return [p[2] for p in wp.EnumPrinters(wp.PRINTER_ENUM_LOCAL | wp.PRINTER_ENUM_CONNECTIONS)]


def _create_dc(name: str, paper_mm: tuple[float, float]) -> int:
    wc, wg, wp = _win32()
    try:
        handle = wp.OpenPrinter(name)
        try:
            dm = wp.GetPrinter(handle, 2)["pDevMode"]
            dm.Orientation = wc.DMORIENT_PORTRAIT
            dm.PaperSize = wc.DMPAPER_USER
            dm.PaperWidth, dm.PaperLength = (round(v * 10) for v in paper_mm)     # 0.1mm 단위
            dm.Scale = 100
            dm.Copies = 1
            dm.Fields |= (wc.DM_ORIENTATION | wc.DM_PAPERSIZE | wc.DM_PAPERWIDTH
                          | wc.DM_PAPERLENGTH | wc.DM_SCALE | wc.DM_COPIES)
            wp.DocumentProperties(0, handle, name, dm, dm, wc.DM_IN_BUFFER | wc.DM_OUT_BUFFER)
        finally:
            wp.ClosePrinter(handle)
        return wg.CreateDC("WINSPOOL", name, dm)
    except PrintError:
        raise
    except Exception as e:
        raise PrintError(f"프린터 '{name}'을(를) 열지 못했습니다: {e}") from e


def open_info(name: str, paper_mm: tuple[float, float]) -> PrinterInfo:
    """프린터 정보만 읽는다. 출력하지 않는다."""
    wc, wg, wp = _win32()
    dc = _create_dc(name, paper_mm)
    try:
        return PrinterInfo(name, wp.GetDeviceCaps(dc, wc.LOGPIXELSX),
                           (wp.GetDeviceCaps(dc, wc.HORZRES), wp.GetDeviceCaps(dc, wc.VERTRES)),
                           (wp.GetDeviceCaps(dc, wc.PHYSICALOFFSETX),
                            wp.GetDeviceCaps(dc, wc.PHYSICALOFFSETY)))
    finally:
        wg.DeleteDC(dc)


def check_fits(info: PrinterInfo, image_px: tuple[int, int], margin_px: int) -> None:
    """빈 여백은 잘려도 되지만, 내용 영역은 상하좌우 모두 찍을 수 있는 곳에 있어야 한다."""
    for start, have, need, side in zip(info.offset_px, info.printable_px, image_px, ("가로", "세로")):
        if start > margin_px or start + have < need - margin_px:
            raise PrintError(f"'{info.name}'이(가) 찍을 수 있는 {side} 범위({start}~{start + have}점)가 "
                             f"라벨 내용({margin_px}~{need - margin_px}점)보다 좁습니다. "
                             "프린터 용지 설정을 확인하세요.")


def to_dib(image: Image.Image):
    """프린터로 보낼 그림. 흑백("1") 그대로 넘기면 흰색이 거의 검정이 되므로 회색조로 바꾼다."""
    from PIL import ImageWin
    return ImageWin.Dib(image.convert("L"))


class _GdiBackend:
    def __init__(self):
        self.wc, self.wg, self.wp = _win32()
        self.dc = None

    def start_doc(self, name, doc_name, paper_mm):
        self.dc = _create_dc(name, paper_mm)
        self.wp.StartDoc(self.dc, (doc_name, None, None, 0))
        self.offset = (self.wp.GetDeviceCaps(self.dc, self.wc.PHYSICALOFFSETX),
                       self.wp.GetDeviceCaps(self.dc, self.wc.PHYSICALOFFSETY))

    def start_page(self):
        self.wp.StartPage(self.dc)

    def draw(self, image):
        from PIL import ImageWin
        x, y = -self.offset[0], -self.offset[1]              # 종이 모서리 기준으로 맞춤
        to_dib(image).draw(ImageWin.HDC(self.dc), (x, y, x + image.width, y + image.height))

    def end_page(self):
        self.wp.EndPage(self.dc)

    def _close(self):
        if self.dc is not None:
            self.wg.DeleteDC(self.dc)
            self.dc = None

    def end_doc(self):
        self.wp.EndDoc(self.dc)
        self._close()

    def abort(self):
        try:
            if self.dc is not None:
                self.wp.AbortDoc(self.dc)
        finally:
            self._close()


def send(name: str, pages: Iterable[Image.Image], doc_name: str, paper_mm: tuple[float, float],
         backend=None) -> int:
    """프린터로 보낸 장수를 돌려준다. '보냄'일 뿐 종이가 나왔다는 뜻은 아니다."""
    count, b = 0, backend
    try:
        for image in pages:
            if count == 0:
                b = b or _GdiBackend()
                b.start_doc(name, doc_name, paper_mm)
            b.start_page()
            b.draw(image)
            b.end_page()
            count += 1
        if count:
            b.end_doc()
    except BaseException as e:
        if b is not None:
            try:
                b.abort()
            except Exception:
                pass                                         # 원래 오류를 가리지 않는다
        if isinstance(e, PrintError) or not isinstance(e, Exception):
            raise
        raise PrintError(f"{count}장을 보낸 뒤 멈췄습니다: {e}") from e
    return count


def queued(name: str) -> int:
    """프린터 대기열에 남은 인쇄 작업 수."""
    try:
        import win32print
        handle = win32print.OpenPrinter(name)
        try:
            return len(win32print.EnumJobs(handle, 0, 999, 1))
        finally:
            win32print.ClosePrinter(handle)
    except Exception as e:
        raise PrintError(f"프린터 대기열을 확인하지 못했습니다 ({type(e).__name__}).") from e
