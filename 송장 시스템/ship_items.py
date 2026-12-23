"""라벨에 찍을 상품 줄 준비: 같은 상품 합치기와 정렬 (AX-20261029-01). 화면·DB와 떨어진 순수 함수."""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Callable, Iterable

from ship_model import LabelItem, item_mark


def natural_key(text: str) -> tuple:
    """숫자는 크기로 비교한다(2 < 10). 빈 값은 맨 뒤."""
    text = text.strip()
    parts = tuple((0, int(p), "") if p.isascii() and p.isdigit() else (1, 0, p)
                  for p in re.split(r"([0-9]+)", text) if p)
    return (not text, parts, text)


def _name(i: LabelItem) -> tuple:
    return natural_key(item_mark(i)[1])              # '◀샘플▶' 글자는 빼고 비교


def _by_location(i: LabelItem) -> tuple:
    return natural_key(i.location), _name(i)


# 화면에 보일 이름과 정렬 기준. 기준이 같으면 로케이션 순으로 놓는다.
SORTS: dict[str, tuple[str, Callable[[LabelItem], tuple] | None]] = {
    "location": ("로케이션순", _by_location),
    "main_first": ("본품 먼저, 사은품 나중", lambda i: (bool(item_mark(i)[0]), _by_location(i))),
    "name": ("상품명순", lambda i: (_name(i), _by_location(i))),
    "code": ("옵션코드순", lambda i: (natural_key(i.option_code), _by_location(i))),
    "qty": ("수량 많은 순", lambda i: (-i.qty, _by_location(i))),
    "original": ("파일 순서 그대로", None),
}
DEFAULT_SORT = "location"


def merge_items(items: Iterable[LabelItem]) -> tuple[LabelItem, ...]:
    """로케이션·상품명·옵션코드·표식(샘플·사은품)이 모두 같은 줄만 수량을 더한다."""
    merged: dict[tuple, LabelItem] = {}
    for i in items:
        key = (i.location, i.option_code, item_mark(i))
        merged[key] = replace(i, qty=merged[key].qty + i.qty) if key in merged else i
    return tuple(merged.values())


def prepare_items(items: Iterable[LabelItem], sort: str = DEFAULT_SORT) -> tuple[LabelItem, ...]:
    if sort not in SORTS:
        raise ValueError(f"모르는 정렬입니다: {sort}")
    merged, key = merge_items(items), SORTS[sort][1]
    return merged if key is None else tuple(sorted(merged, key=key))
