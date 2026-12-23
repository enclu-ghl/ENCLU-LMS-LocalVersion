"""이지어드민 송장 업로드용 엑셀 (AX-20261029-01 2단계).

KSE 목록(26열)에서 머리글 줄만 지운다. 이지어드민은 L열 관리번호로 주문을 찾아 C열 송장번호를 넣는다.
받는 사람 정보가 들어 있는 파일이므로 값은 화면·오류 문구·기록에 남기지 않는다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from openpyxl import load_workbook

from ship_files import FileError
from ship_model import is_valid_tracking

HEADER = ["번호", "등록일", "접수번호", "배송상태", "배송타입", "도착지송장번호", "판매마켓", "주문일", "주문번호",
          "장바구니번호", "상품코드", "판매자코드", "상품명(판매마켓대표상품명)", "옵션명", "옵션코드", "금액", "수량",
          "받는사람", "받는사람전화", "우편번호", "주소", "사이즈", "실무게", "부피무게", "적용무게", "RegionName"]
TRACKING, MARKET, MGMT = HEADER.index("접수번호"), HEADER.index("판매마켓"), HEADER.index("판매자코드")


@dataclass
class Upload:
    path: str
    rows: int
    trackings: set[str]
    warnings: list[str]


def _values(ws) -> list[list]:
    return [[c.value for c in r] for r in ws.iter_rows(max_col=max(len(HEADER), ws.max_column))]


def _new_path(src: str) -> str:
    base = os.path.splitext(src)[0] + "_업로드"
    path, n = base + ".xlsx", 2
    while os.path.exists(path):
        path, n = f"{base}({n}).xlsx", n + 1
    return path


def make_upload(src: str) -> Upload:
    """원본 옆에 '이름_업로드.xlsx'를 만든다. 기존 파일은 덮어쓰지 않는다."""
    name = os.path.basename(src)
    try:
        wb = load_workbook(src)
    except Exception as e:
        raise FileError(f"{name}: 파일을 읽지 못했습니다 ({type(e).__name__}).") from e
    ws = wb.worksheets[0]
    rows = _values(ws)
    if not rows or [str(v or "").strip() for v in rows[0]] != HEADER:
        raise FileError(f"{name}: KSE 목록(26열)과 열 순서가 다릅니다. 이지어드민은 열 위치로 읽으므로 만들지 않았습니다.")
    body = rows[1:]
    if not body:
        raise FileError(f"{name}: 머리글만 있고 내용이 없습니다.")
    bad = sum(not is_valid_tracking(str(r[TRACKING] or "")) for r in body)
    if bad:
        raise FileError(f"{name}: 송장번호 형식이 다른 줄이 {bad}개 있습니다 (K+숫자 13자리가 아님).")
    by_mgmt: dict[str, set[str]] = {}
    lost = 0
    for r in body:
        if str(r[MARKET] or "").lower() == "gift":
            continue
        mgmt = str(r[MGMT] or "").strip()
        lost += not mgmt.isdigit()
        if mgmt:
            by_mgmt.setdefault(mgmt, set()).add(r[TRACKING])
    double = [m for m, t in by_mgmt.items() if len(t) > 1]
    if double:
        raise FileError(f"{name}: 관리번호 하나에 송장번호가 둘 이상입니다: {', '.join(double[:5])}")
    path = _new_path(src)
    ws.delete_rows(1)
    try:
        wb.save(path)
        same = _values(load_workbook(path).worksheets[0]) == body         # 저장한 파일을 다시 읽어 모든 칸 대조
    except Exception as e:
        _remove(path)
        raise FileError(f"{name}: 저장하지 못했습니다 ({type(e).__name__}).") from e
    if not same:
        _remove(path)
        raise FileError(f"{name}: 저장한 값이 원본과 달라 파일을 지웠습니다.")
    warnings = [f"관리번호가 없거나 숫자가 아닌 줄 {lost}개 — 이지어드민이 주문을 찾지 못할 수 있습니다."] if lost else []
    return Upload(path, len(body), {r[TRACKING] for r in body}, warnings)


def _remove(path: str) -> None:
    if os.path.exists(path):
        os.remove(path)
