"""송장 검사·사은품 요약·라벨 자료 만들기 (AX-20261029-01 2단계). 화면·DB와 떨어진 순수 함수."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Mapping

from ship_files import Loaded, Order, Waybill, marked
from ship_items import DEFAULT_SORT, prepare_items
from ship_model import LabelData, is_valid_tracking, item_mark

NO_BRAND = "판매처 없음"
MARKET_NAMES = {"amazon": "아마존", "rakuten": "라쿠텐"}              # KSE 마켓 → 판매처 이름의 앞말
_SHOP = re.compile(r"([0-9]{6})-[0-9]{8}-")                          # 라쿠텐 번호 맨 앞은 점포 번호


def channel_key(w: Waybill) -> str:
    """판매처를 사람이 정해 둘 때의 묶음: 마켓 | KSE 별칭 | 점포 번호."""
    shop = _SHOP.match(w.cart_nos[0]) if w.cart_nos else None
    return "|".join((w.market.lower(), w.brands[0] if w.brands else "", shop.group(1) if shop else ""))


def resolve_channels(waybills: list[Waybill], dongs: Mapping[str, str],
                     choices: Mapping[str, str]) -> dict[str, list[Waybill]]:
    """송장마다 판매처를 정하고, 정하지 못한 송장을 묶음별로 돌려준다. 후보가 둘이면 추측하지 않는다."""
    unknown: dict[str, list[Waybill]] = {}
    for w in waybills:
        key, alias = channel_key(w), w.brands[0] if w.brands else ""
        word = MARKET_NAMES.get(w.market.lower())
        near = [c for c in dongs if word and c.startswith(word)]
        w.channel = ""
        if alias in dongs:
            w.channel = alias
        elif choices.get(key) in dongs:
            w.channel = choices[key]
        elif len(near) == 1:
            w.channel = near[0]
        else:
            unknown.setdefault(key, []).append(w)
    return unknown


def fill_locations(waybills: list[Waybill], zones: Mapping[str, str]) -> int:
    """KSE 파일에 위치가 없는 상품만 피킹존 자료(옵션코드 → 위치)로 채우고, 채운 줄 수를 돌려준다.

    KSE는 샘플존 'S'를 빼고 보낸다.
    """
    n = 0
    for w in waybills:
        for k, item in enumerate(w.items):
            if not item.location and item.option_code in zones:
                w.items[k] = replace(item, location=zones[item.option_code])
                n += 1
    return n


@dataclass
class Result:
    rows: list[tuple[Waybill, tuple[str, ...], tuple[str, ...]]]      # (송장, 막음 이유, 경고)
    missing_orders: list[Order]                                       # 원본에 있는데 KSE에 없는 주문
    orders_checked: bool                                              # 원본을 넣지 않았으면 False


def _blocks(w: Waybill) -> list[str]:
    out = []
    if not is_valid_tracking(w.tracking_no):
        out.append("송장번호 형식이 다릅니다 (K+숫자 13자리가 아님)")
    if w.bad_rows or not w.items:
        out.append(f"상품 줄을 읽지 못했습니다 ({w.bad_rows or 1}행)")
    if len(w.brands) > 1:
        out.append("한 송장에 판매처가 둘 이상입니다")
    if len(w.cart_nos) > 1:
        out.append("한 송장에 장바구니가 둘 이상입니다")
    return out


def _warnings(w: Waybill, dongs: dict[str, str] | None, carts: dict[str, set[str]] | None) -> list[str]:
    out = []
    if not w.brand:
        out.append(NO_BRAND)
    elif dongs is not None and w.brand not in dongs:
        out.append(f"동 미등록 판매처: {w.brand}")
    if any(not i.location for i in w.items):
        out.append("로케이션 없음")
    if carts is not None:
        # 라쿠텐은 이지어드민 주문번호가 KSE 장바구니번호에 들어 있다
        lost = [] if set(w.cart_nos) & carts.keys() else [o for o in w.orders if o not in carts]
        if lost:
            out.append(f"이지어드민 원본에 없는 주문: {', '.join(lost)}")
        if any(o in carts and not carts[o] & set(w.cart_nos) for o in w.orders):
            out.append("장바구니번호가 원본과 다름")
    if w.flags:
        out.append(f"KSE 표시: {', '.join(w.flags)}")
    return out


def check(loaded: Loaded, dongs: dict[str, str] | None = None) -> Result:
    """dongs(판매처 → 동)가 없으면 동은 검사하지 않는다."""
    carts: dict[str, set[str]] | None = None
    if loaded.orders:
        carts = {}
        for o in loaded.orders:
            carts.setdefault(o.order_no, set()).add(o.cart_no)
    in_kse = {o for w in loaded.waybills for o in (*w.orders, *w.cart_nos)}
    missing = [o for o in loaded.orders
               if o.order_no not in in_kse and (not o.carrier or "KSE" in o.carrier.upper())]
    return Result([(w, tuple(_blocks(w)), tuple(_warnings(w, dongs, carts))) for w in loaded.waybills],
                  missing, carts is not None)


@dataclass
class GiftSummary:
    brand: str
    total: int
    gifts: list[tuple[str, list[Waybill]]]                            # (사은품 이름, 들어간 송장) 많은 순
    without: list[Waybill]


def gift_summary(waybills: list[Waybill]) -> list[GiftSummary]:
    brands: dict[str, list[Waybill]] = {}
    for w in waybills:
        brands.setdefault(w.brand or NO_BRAND, []).append(w)
    out = []
    for brand, group in sorted(brands.items()):
        gifts: dict[str, list[Waybill]] = {}
        without = []
        for w in group:
            names = {item_mark(i)[1] for i in w.items if marked(i)}
            for n in names:
                gifts.setdefault(n, []).append(w)
            if not names:
                without.append(w)
        out.append(GiftSummary(brand, len(group), sorted(gifts.items(), key=lambda g: (-len(g[1]), g[0])), without))
    return out


def to_label(w: Waybill, date: str, seq: int = 1, total: int = 1, sort: str = DEFAULT_SORT,
             dongs: dict[str, str] | None = None, reprint_count: int = 0, box: str = "") -> LabelData:
    return LabelData(w.tracking_no, w.service, w.region, w.orders[0] if w.orders else "", w.brand, w.market,
                     prepare_items(w.items, sort), date, seq, total, reprint_count,
                     cart_no=w.cart_nos[0] if w.cart_nos else "", order_count=max(1, len(w.orders)),
                     dong=(dongs or {}).get(w.brand, ""), box=box)
