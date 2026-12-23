"""송장 라벨 자료 형식 (AX-20261029-01 1단계). 화면·DB·프린터와 떨어진 순수 자료."""
from __future__ import annotations

import re
from dataclasses import dataclass

NO_LOCATION = "위치 없음"
MAX_LOCATION_PARTS = 4
_TRACKING = re.compile(r"K[0-9]{13}")


@dataclass(frozen=True)
class LabelItem:
    location: str
    name: str
    qty: int
    is_gift: bool = False
    option_code: str = ""


@dataclass(frozen=True)
class LabelData:
    tracking_no: str
    service: str
    region: str
    order_no: str
    brand: str
    market: str
    items: tuple[LabelItem, ...]
    date: str
    seq: int
    total: int
    reprint_count: int = 0
    cart_no: str = ""
    order_count: int = 1           # 이 송장에 묶인 주문번호 수 (2 이상 = 합포)
    dong: str = ""
    box: str = ""                  # 박스 이름, '박스 확인' 등. 비면 찍지 않는다


_MARK = re.compile(r"\s*[\[◀(<【]\s*(샘플|사은품|증정품?|비매품)\s*[\]▶)>】]\s*")


def item_mark(item: LabelItem) -> tuple[str, str]:
    """(표식, 표시를 뺀 이름). 이름 맨 앞의 [샘플]·◀샘플▶·[사은품]만 인정한다.

    '[sample market]'처럼 비슷해 보이는 판매 상품이 있어 정확한 모양만 본다. 표시가 없는 사은품 행은 '사은품'.
    """
    m = _MARK.match(item.name)
    if m:
        return ("샘플" if m.group(1) == "샘플" else "사은품"), item.name[m.end():].strip()
    return ("사은품" if item.is_gift else ""), item.name.strip()


def split_location(value: str | None) -> tuple[str, ...]:
    """'-'로 나눈 1~4칸. 빈 칸이 생기거나 5칸 이상이면 나누지 않고 원래 값 그대로."""
    text = (value or "").strip()
    if not text:
        return (NO_LOCATION,)
    parts = tuple(p.strip() for p in text.split("-"))
    if len(parts) > MAX_LOCATION_PARTS or not all(parts):
        return (text,)
    return parts


def is_valid_tracking(value: str) -> bool:
    return _TRACKING.fullmatch(value) is not None


_FAKE_LOCATIONS = ("AA-05-01-02", "DI-15", "TF-03-03", "S")
_FAKE_NAMES = ("샘플 크림 50ml", "샘플 토너 200ml", "샘플 선크림 50ml", "샘플 마스크팩 10매")


def fake_label(n_items: int, seq: int = 1, total: int = 1, reprint_count: int = 0,
               long_names: bool = False) -> LabelData:
    """시험용 가짜 라벨. 실제 송장번호·브랜드·개인정보를 쓰지 않는다."""
    items = []
    for i in range(n_items):
        name = _FAKE_NAMES[i % len(_FAKE_NAMES)]
        if long_names:
            name = ("띄어쓰기없는아주긴샘플상품명" * 5)[:52] + f"{i + 1:03d}"      # 55자
        items.append(LabelItem(_FAKE_LOCATIONS[i % len(_FAKE_LOCATIONS)], name, i % 3 + 1,
                               is_gift=i % 4 == 3, option_code=f"SAMPLE{i % 4 + 1:03d}"))
    return LabelData(f"K{seq:013d}", "KSE Light", "E", f"{seq:010d}", "샘플브랜드", "샘플마켓",
                     tuple(items), "2027-01-15", seq, total, reprint_count,
                     cart_no=f"{seq:09d}", dong="A동")