"""출력할 송장을 고르는 조건 (AX-20261029-01). 화면·DB와 떨어져 있다. 빈 칸은 조건 없음, 여러 칸은 모두 만족."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ship_store import Saved, StoreError

ALL = "전체"


def parse_range(text: str, title: str) -> tuple[int, int] | None:
    """'3' → 3만, '2-5' → 2~5, '3-' → 3 이상, '-2' → 2 이하."""
    text = re.sub(r"\s", "", text).replace("~", "-")
    if not text:
        return None
    m = re.fullmatch(r"(\d{0,6})(-?)(\d{0,6})", text)
    if not m or not (m[1] or m[3]):
        raise StoreError(f"{title}: 3, 2-5, 3-, -2 처럼 넣어 주세요.")
    low = int(m[1] or 0)
    high = low if not m[2] else int(m[3] or 10**6)
    if low > high:
        raise StoreError(f"{title}: 앞 숫자가 뒤 숫자보다 큽니다.")
    return low, high


def service_of(s: Saved) -> str:
    return " · ".join(x for x in (s.waybill.service, s.waybill.region) if x)


# 목록에서 고르는 조건: 이름 → 송장에서 값 꺼내기
CHOICES = {
    "동": lambda s: s.dong or "미등록",
    "판매처": lambda s: s.waybill.brand,
    "등록 시간": lambda s: s.when or "시간 없음",
    "묶음": lambda s: s.waybill.batch or "이름 없음",
    "마켓": lambda s: s.waybill.market,
    "구분": lambda s: "합포" if s.waybill.is_combined else "단품",
    "배송·지역": service_of,
    "사은품": lambda s: "있음" if any(i.is_gift for i in s.waybill.items) else "없음",
    "저장한 날": lambda s: f"{s.created_at.astimezone():%m-%d}",
}
# 직접 적는 조건: 이름 → 설명
TEXTS = {"상품": "이름 일부나 옵션코드", "로케이션": "앞부분", "상품 종류 수": "3, 2-5, 3-", "총수량": "1, 2-5, 10-", "송장·주문번호": "여러 개 가능"}


@dataclass(frozen=True)
class Filter:
    """values: 화면에 적힌 그대로의 {조건 이름: 값}. 잘못 적었으면 만들 때 StoreError."""
    values: tuple[tuple[str, str], ...] = ()

    @classmethod
    def read(cls, values: dict[str, str]) -> "Filter":
        f = cls(tuple((k, v.strip()) for k, v in values.items() if v.strip() and v != ALL))
        for title in ("상품 종류 수", "총수량"):
            parse_range(dict(f.values).get(title, ""), title)
        return f

    def __str__(self) -> str:
        def short(k: str, v: str) -> str:
            if k != "송장·주문번호":
                return v[:30]
            numbers = [n for n in re.split(r"[\s,;]+", v) if n]          # 번호는 중간에서 자르지 않는다
            return " ".join(numbers) if len(numbers) <= 5 else f"{numbers[0]} 외 {len(numbers) - 1}개"
        return ", ".join(f"{k} {short(k, v)}" for k, v in self.values)

    def pick(self, rows: list[Saved]) -> list[Saved]:
        v = dict(self.values)
        words = v.get("상품", "").casefold().split()
        loc = v.get("로케이션", "").casefold()
        kinds, total = (parse_range(v.get(t, ""), t) for t in ("상품 종류 수", "총수량"))
        numbers = {n.upper() for n in re.split(r"[\s,;]+", v.get("송장·주문번호", "")) if n}

        def ok(s: Saved) -> bool:
            w = s.waybill
            return (all(get(s) == v[k] for k, get in CHOICES.items() if k in v)
                    and (not words or any(i.option_code.casefold() == " ".join(words) or all(x in i.name.casefold() for x in words) for i in w.items))
                    and (not loc or any(i.location.casefold().startswith(loc) for i in w.items))
                    and (not kinds or kinds[0] <= len(w.items) <= kinds[1])
                    and (not total or total[0] <= sum(i.qty for i in w.items) <= total[1])
                    and (not numbers or w.tracking_no in numbers or any(n.upper() in numbers for n in (*w.orders, *w.cart_nos))))
        return [s for s in rows if ok(s)]
