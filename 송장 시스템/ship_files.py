"""KSE 목록·이지어드민 원본 읽기 (AX-20261029-01 2단계).

파일 종류는 머리글로 알아낸다. 받는 사람 이름·전화·주소 열은 읽은 즉시 버리고 필요한 열만 남긴다.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Iterable

from ship_model import LabelItem, item_mark

PACK = "상품명(Pick&Packing)"
KSE_NEED = ("마켓", "접수번호", "주문번호", "장바구니번호", "배송타입", "API별칭", "옵션코드", PACK, "RegionName", "item type")
KSE_FLAGS = ("통관이슈-확인필요", "통관이슈-수정검토필요", "CS")
CART_NAMES = ("장바구니번호", "주문상세번호")           # 이지어드민 다운로드 양식에 따라 이름이 다르다


class FileError(Exception):
    """사용자에게 그대로 보여 줄 문구. 파일 내용(개인정보)은 넣지 않는다."""


@dataclass(frozen=True)
class Order:
    order_no: str
    cart_no: str
    mgmt_no: str
    carrier: str
    file: str


@dataclass
class Waybill:
    tracking_no: str
    service: str
    region: str
    market: str = ""
    brands: tuple[str, ...] = ()                      # KSE의 API별칭
    channel: str = ""                                 # 동을 찾을 때 쓰는 판매처 (ship_check가 정한다)
    orders: tuple[str, ...] = ()
    cart_nos: tuple[str, ...] = ()
    items: list[LabelItem] = field(default_factory=list)
    bad_rows: int = 0                                 # 상품을 확실히 나누지 못한 행 수
    flags: tuple[str, ...] = ()

    @property
    def is_combined(self) -> bool:
        """합포 = 서로 다른 주문번호 2개 이상 (사용자 기준, 2026-12-23)."""
        return len(self.orders) > 1

    @property
    def brand(self) -> str:
        return self.channel or (self.brands[0] if self.brands else "")


@dataclass
class Loaded:
    waybills: list[Waybill]
    orders: list[Order]
    files: list[tuple[str, str, int]]                 # (파일 이름, 종류, 줄 수)
    uploads: list[str] = field(default_factory=list)  # 이지어드민 업로드용 KSE 목록(26열) 경로


# ── 표 읽기 ──
def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _table(path: str) -> list[list[str]]:
    with open(path, "rb") as f:
        head = f.read(512)
    if not head.strip():
        raise FileError("파일이 비어 있습니다.")
    if head.startswith(b"PK"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.worksheets[0]
            ws.reset_dimensions()                     # 크기 정보가 틀린 파일도 끝까지 읽는다
            return [[_text(c) for c in row] for row in ws.iter_rows(values_only=True)]
        finally:
            wb.close()
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        import xlrd
        sheet = xlrd.open_workbook(path).sheet_by_index(0)
        return [[_text(v) for v in sheet.row_values(i)] for i in range(sheet.nrows)]
    from bs4 import BeautifulSoup                      # 이지어드민 .xls는 HTML 표다
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        table = BeautifulSoup(f.read(), "lxml").find("table")
    if table is None:
        raise FileError("엑셀 표를 찾지 못했습니다.")
    return [[_text(c.get_text()) for c in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]


def _records(rows: list[list[str]], names: Iterable[str]) -> list[dict[str, str]]:
    """필요한 열만 남긴다. 같은 이름의 열이 둘이면 앞의 것."""
    header = rows[0]
    at = {n: header.index(n) for n in names if n in header}
    return [{n: (r[i] if i < len(r) else "") for n, i in at.items()} for r in rows[1:] if any(r)]


def _read(path: str) -> tuple[str, list[dict[str, str]]]:
    try:
        rows = _table(path)
    except FileError:
        raise
    except PermissionError as e:
        raise FileError("파일을 열 수 없습니다. 엑셀에서 열려 있으면 닫아 주세요.") from e
    except Exception as e:
        raise FileError(f"파일을 읽지 못했습니다 ({type(e).__name__}).") from e
    if not rows:
        raise FileError("파일이 비어 있습니다.")
    header = set(rows[0])
    if "접수번호" in header and "도착지송장번호" in header and PACK not in header:
        kind, names, lack = "KSE 목록", ("접수번호",), []
    elif "접수번호" in header and PACK in header:
        kind, names, lack = "KSE", (rows[0][0], *KSE_NEED, *KSE_FLAGS), [n for n in KSE_NEED if n not in header]
    elif {"주문번호", "관리번호"} <= header and header & set(CART_NAMES):
        kind, names, lack = "이지어드민", ("주문번호", *CART_NAMES, "관리번호", "택배사"), []
    else:
        raise FileError("모르는 양식입니다. KSE 주문 파일이나 이지어드민 원본인지 확인해 주세요.")
    if lack:
        raise FileError(f"KSE 파일에 필요한 열이 없습니다: {', '.join(lack)}")
    records = _records(rows, names)
    if not records:
        raise FileError("머리글만 있고 내용이 없습니다.")
    return kind, records


# ── 상품 줄 나누기 ──
_LOC = re.compile(r"\[([0-9A-Za-z\- ]*)\]\s*")
_QTY = re.compile(r"(.+)\(([0-9]+)\)", re.S)
_SPLITS = (re.compile(r"(?<=[0-9]\)),\s*(?=\[)"), re.compile(r"(?<=[0-9]\)),\s*"))


def split_pack(text: str, count: int) -> list[tuple[str, str, int]] | None:
    """'[로케이션] 상품명(수량), …'을 나눈다. 옵션코드 수(count)와 맞지 않으면 None."""
    for splitter in _SPLITS:
        parts = [p.strip() for p in splitter.split(text.strip())]
        if len(parts) != count:
            continue
        out = []
        for part in parts:
            loc = _LOC.match(part)
            body = _QTY.fullmatch(part[loc.end():] if loc else part)
            if not body or not body.group(1).strip() or int(body.group(2)) < 1:
                break
            out.append((loc.group(1).strip() if loc else "", body.group(1).strip(), int(body.group(2))))
        if len(out) == count:
            return out
    return None


_BUNDLE = re.compile(r"★\s*([0-9]+)\s*EA\s*★", re.I)
_LATE_LOC = re.compile(r"(\s*[\[◀][^\]▶]*[\]▶]\s*)\[([0-9A-Za-z]+(?:-[0-9A-Za-z]+)*-[0-9]+)\]\s*(?=\S)")


def tidy(loc: str, name: str, qty: int) -> tuple[str, str, int]:
    """이지어드민과 같은 위치·이름·낱개 수량으로 맞춘다.

    '★3EA★ 크림' 1개는 낱개 3개다. 수량을 곱하면 표시도 이름에서 빼야 9개로 읽히지 않는다.
    """
    if not loc:
        m = _LATE_LOC.match(name)
        if m and item_mark(LabelItem("", name, 1))[0]:
            loc, name = m.group(2), m.group(1) + name[m.end():]
    found = _BUNDLE.findall(name)
    if len(found) == 1 and int(found[0]) > 0:
        name, qty = _BUNDLE.sub(" ", name), qty * int(found[0])
    name = " ".join(name.split())
    if name.endswith("]") and name.count("]") > name.count("["):       # KSE가 이름 끝에 붙인 짝 없는 괄호
        name = name[:-1].rstrip()
    return loc, name, qty


def _codes(text: str) -> list[str]:
    """옵션코드 목록. 뒤의 '*5'는 수량 표시라 뗀다 (수량은 상품명 쪽 값을 쓴다)."""
    return [re.sub(r"\*[0-9]+$", "", c.strip()) for c in text.split(",")]


def _group(records: list[dict[str, str]]) -> list[Waybill]:
    found: dict[str, Waybill] = {}

    def add(values: tuple[str, ...], value: str) -> tuple[str, ...]:
        return values if not value or value in values else (*values, value)
    for r in records:
        no = r["접수번호"]
        w = found.setdefault(no, Waybill(no, r["배송타입"], r["RegionName"][:1].upper()))
        gift = r["item type"].lower() == "gift" or r["마켓"].lower() == "gift"
        w.orders = add(w.orders, r["주문번호"])
        w.cart_nos = add(w.cart_nos, r["장바구니번호"])
        w.brands = add(w.brands, r["API별칭"])
        if not gift and not w.market:
            w.market = r["마켓"]
        for name in KSE_FLAGS:
            if r.get(name):
                w.flags = add(w.flags, name)
        codes = _codes(r["옵션코드"])
        parts = split_pack(r[PACK], len(codes))
        if parts is None:
            w.bad_rows += 1
            continue
        w.items += [LabelItem(*tidy(*part), gift, code) for part, code in zip(parts, codes)]
    return list(found.values())


def load(paths: Iterable[str]) -> Loaded:
    """고른 파일을 모두 읽는다. KSE 파일은 하나 이상, 이지어드민 원본은 없어도 된다."""
    rows: dict[str, dict[str, str]] = {}
    orders: dict[tuple[str, str], Order] = {}
    files, uploads = [], []
    for path in paths:
        name = os.path.basename(path)
        try:
            kind, records = _read(path)
        except FileError as e:
            raise FileError(f"{name}: {e}") from e.__cause__
        files.append((name, kind, len(records)))
        if kind == "KSE 목록":
            uploads.append(path)
            continue
        for n, r in enumerate(records):
            if kind == "KSE":                         # 첫 열은 KSE 행 번호: 다시 받은 같은 행은 한 번만
                rows[next(iter(r.values())) or f"{name}#{n}"] = r
            elif r["주문번호"]:
                cart = next(r[c] for c in CART_NAMES if c in r)
                orders[r["주문번호"], cart] = Order(r["주문번호"], cart, r["관리번호"], r.get("택배사", ""), name)
    if not rows:
        raise FileError("KSE 주문 파일(53열)을 함께 골라 주세요.")
    return Loaded(_group(list(rows.values())), list(orders.values()), files, uploads)


def marked(item: LabelItem) -> bool:
    return bool(item_mark(item)[0])
