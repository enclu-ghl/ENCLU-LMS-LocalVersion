import random
import unittest

from ship_items import DEFAULT_SORT, SORTS, merge_items, prepare_items
from ship_model import LabelItem


def item(loc, name, qty=1, gift=False, code=""):
    return LabelItem(loc, name, qty, gift, code)


class MergeTest(unittest.TestCase):
    def test_same_product_is_summed(self):
        got = merge_items([item("D-1", "가", 1, code="1"), item("D-2", "나", 1, code="2"), item("D-1", "가", 2, code="1")])
        self.assertEqual(got, (item("D-1", "가", 3, code="1"), item("D-2", "나", 1, code="2")))

    def test_different_things_stay_apart(self):      # 하나라도 다르면 합치지 않는다
        base = item("D-1", "가", code="1")
        for other in (item("D-2", "가", code="1"), item("D-1", "나", code="1"),
                      item("D-1", "가", code="01"), item("D-1", "가", gift=True, code="1")):
            with self.subTest(other=other):
                self.assertEqual(merge_items([base, other]), (base, other))

    def test_bundled_and_gift_row_merge(self):       # 옵션에 묶인 샘플과 KSE 사은품 행이 같은 상품이면 합친다
        got = merge_items([item("D-1", "◀샘플▶ 가", code="1"), item("D-1", "◀샘플▶ 가", 2, True, "1")])
        self.assertEqual([i.qty for i in got], [3])

    def test_name_sort_ignores_mark(self):
        got = prepare_items([item("A-1", "◀샘플▶ 나"), item("A-2", "가"), item("A-3", "[사은품] 다")], "name")
        self.assertEqual([i.location for i in got], ["A-2", "A-1", "A-3"])

    def test_marked_items_go_last(self):
        got = prepare_items([item("A-1", "◀샘플▶ 가"), item("B-1", "나"), item("A-2", "다", gift=True)], "main_first")
        self.assertEqual([i.location for i in got], ["B-1", "A-1", "A-2"])


class SortTest(unittest.TestCase):
    ITEMS = (item("DJ-23", "다", 1, True, "V2"), item("DF-10", "나", 5, False, "V10"),
             item("DF-2", "라2", 2, False, "V1"), item("", "가", 1, False, ""), item("DA-1", "라10", 1, True, "V3"))

    def names(self, key):
        return [i.name for i in prepare_items(self.ITEMS, key)]

    def test_each_sort(self):
        want = {
            "location": ["라10", "라2", "나", "다", "가"],          # 2 < 10, 위치 없음은 맨 뒤
            "main_first": ["라2", "나", "가", "라10", "다"],
            "name": ["가", "나", "다", "라2", "라10"],
            "code": ["라2", "다", "라10", "나", "가"],
            "qty": ["나", "라2", "라10", "다", "가"],
            "original": ["다", "나", "라2", "가", "라10"],
        }
        self.assertEqual(set(want), set(SORTS))
        for key, names in want.items():
            with self.subTest(key=key):
                self.assertEqual(self.names(key), names)

    def test_default_and_unknown(self):
        self.assertEqual(DEFAULT_SORT, "location")
        self.assertEqual(prepare_items(self.ITEMS), prepare_items(self.ITEMS, "location"))
        with self.assertRaises(ValueError):
            prepare_items(self.ITEMS, "없는정렬")

    def test_quantity_never_lost(self):              # 무작위 500묶음: 어떤 정렬도 수량을 잃지 않는다
        rnd = random.Random(1)
        for _ in range(500):
            items = [item(rnd.choice(("", "S", "A-1", "A-10", "FA0605", "１-²", "가-1")), rnd.choice("가나다"),
                          rnd.randint(1, 9), rnd.random() < .3, rnd.choice(("", "1", "01", "A1", "8806076021039")))
                     for _ in range(rnd.randint(1, 31))]
            totals = {}
            for i in items:
                k = (i.location, i.name, i.is_gift, i.option_code)
                totals[k] = totals.get(k, 0) + i.qty
            for key in SORTS:
                got = prepare_items(items, key)
                self.assertEqual({(i.location, i.name, i.is_gift, i.option_code): i.qty for i in got}, totals)
                self.assertEqual(len(got), len(totals))


class RankTest(unittest.TestCase):
    def test_two_ranks(self):
        rows = [LabelItem("A-1", "나", 1, True, "1"), LabelItem("A-2", "가", 3, False, "2"), LabelItem("A-3", "다", 5, False, "3"), LabelItem("A-0", "라", 9, True, "4")]
        for sort, want in (("main_first", "2341"), ("main_first+qty", "3241"), ("qty+name", "4321"), ("original+qty", "1234"), ("main_first+original", "2314")):
            self.assertEqual("".join(i.option_code for i in prepare_items(rows, sort)), want, sort)
        for bad in ("", "qty+", "qty+모름"):
            with self.assertRaises(ValueError):
                prepare_items(rows, bad)


if __name__ == "__main__":
    unittest.main()
