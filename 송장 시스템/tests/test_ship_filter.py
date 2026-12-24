import unittest
from datetime import datetime, timezone

from ship_files import Waybill
from ship_filter import CHOICES, TEXTS, Filter, parse_range
from ship_model import LabelItem
from ship_store import Saved, StoreError


def one(n, dong="A동", brand="가", market="큐텐", region="E", orders=None, items=((("A-1", "수분 크림 50ml", 1, False, "C1")),)):
    w = Waybill(f"K{n:013d}", "KSE Light", region, market, (brand,), brand, orders or (f"{n:04d}",), (f"cart{n}",), [LabelItem(*i) for i in items])
    return Saved(w, dong, datetime(2026, 12, 23, 3, tzinfo=timezone.utc), False)


ROWS = [one(1), one(2, "B동", "나", "라쿠텐", "W"), one(3, orders=("77", "78")),
        one(4, items=(("B-2", "선 크림", 2, False, "C2"), ("S", "샘플 팩", 3, True, "C3"))), one(5, "")]
ROWS[1].waybill.registered, ROWS[1].waybill.batch = datetime(2026, 12, 23, 9, 14), "싱글"


class FilterTest(unittest.TestCase):
    def pick(self, **kw):
        return [int(s.waybill.tracking_no[1:]) for s in Filter.read({k.replace("_", " "): v for k, v in kw.items()}).pick(ROWS)]

    def test_each(self):
        cases = [({}, [1, 2, 3, 4, 5]), ({"동": "전체"}, [1, 2, 3, 4, 5]), ({"동": "B동"}, [2]), ({"동": "미등록"}, [5]), ({"판매처": "나"}, [2]),
                 ({"마켓": "라쿠텐"}, [2]), ({"구분": "합포"}, [3]), ({"구분": "단품", "동": "A동"}, [1, 4]), ({"배송·지역": "KSE Light · W"}, [2]),
                 ({"사은품": "있음"}, [4]), ({"등록 시간": "12-23 09:14"}, [2]), ({"등록 시간": "시간 없음"}, [1, 3, 4, 5]),
                 ({"묶음": "싱글"}, [2]), ({"묶음": "이름 없음"}, [1, 3, 4, 5]), ({"저장한 날": "12-23"}, [1, 2, 3, 4, 5]), ({"저장한 날": "12-22"}, []),
                 ({"상품": "크림 선"}, [4]), ({"상품": "c3"}, [4]), ({"상품": "C"}, []), ({"로케이션": "b"}, [4]), ({"로케이션": "-2"}, []),
                 ({"상품_종류_수": "2-"}, [4]), ({"총수량": "5"}, [4]), ({"총수량": "-1"}, [1, 2, 3, 5]),
                 ({"송장·주문번호": "k0000000000001, 78\ncart2"}, [1, 2, 3])]
        for kw, want in cases:
            with self.subTest(kw=kw):
                self.assertEqual(self.pick(**kw), want)
        self.assertEqual({k.replace("_", " ") for kw, _ in cases for k in kw}, {*CHOICES, *TEXTS})       # 빠진 조건 없이 시험

    def test_text(self):                              # 확인 창에 번호가 중간에서 잘려 나오지 않는다
        no = [f"K{n:013d}" for n in range(1, 8)]
        self.assertEqual(str(Filter.read({"송장·주문번호": "\n".join(no[:3])})), "송장·주문번호 " + " ".join(no[:3]))
        self.assertEqual(str(Filter.read({"동": "A동", "송장·주문번호": ", ".join(no)})), f"동 A동, 송장·주문번호 {no[0]} 외 6개")

    def test_range(self):
        self.assertEqual([parse_range(t, "x") for t in ("", "3", "2~5", " 3 - ", "-2")], [None, (3, 3), (2, 5), (3, 10**6), (0, 2)])
        for bad in ("많이", "5-2", "-", "1-2-3", "1.5"):
            with self.subTest(bad=bad), self.assertRaises(StoreError):
                Filter.read({"총수량": bad})


if __name__ == "__main__":
    unittest.main()
