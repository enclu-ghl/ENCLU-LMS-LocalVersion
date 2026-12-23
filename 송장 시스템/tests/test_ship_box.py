import os
import shutil
import tempfile
import unittest

import ship_box
import ship_schema
from ship_box import CALC, FIXED, UNKNOWN, Boxes, key_text, make_key, packs, parse_key
from ship_model import LabelItem, fake_label
from ship_render import render
from ship_store import StoreError
from tests.test_ship_store import StoreCase


def K(*pairs):
    return make_key(pairs)


class PickTest(unittest.TestCase):
    def setUp(self):
        self.b = Boxes({K(("A", 1)): "B-16", K(("E", 1)): "안전0", K(("A", 1), ("C", 1)): "B-53"},
                       {"A": (7, 7, 6), "C": (14, 4, 4), "E": (9, 6, 2), "종이": (16.5, 12, 0.1), "큰것": (45, 10, 10), "D": (19, 14, 9)})

    def test_keys(self):
        self.assertEqual(parse_key("A*2+B+A*2"), (("A", 4), ("B", 1)))
        self.assertEqual(parse_key("0000000000017"), (("0000000000017", 1),))
        self.assertEqual(parse_key(key_text(K(("B", 1), ("A", 3)))), K(("A", 3), ("B", 1)))
        self.assertIsNone(ship_box.key_of([LabelItem("", "x", 1)]))
        self.assertEqual(ship_box.key_of([LabelItem("", "x", 1, option_code="A"), LabelItem("", "x", 2, True, "A")]), K(("A", 3)))

    def pick(self, *pairs):
        p = self.b.pick(K(*pairs))
        return p.name, p.how

    def test_order(self):
        self.assertEqual(self.pick(("A", 1)), ("B-16", FIXED))
        self.assertEqual(self.pick(("C", 1), ("A", 1)), ("B-53", FIXED))
        self.assertEqual(self.pick(("A", 1), ("종이", 1)), ("B-16", CALC))       # 종이 한 장은 박스를 바꾸지 않는다
        self.assertEqual(self.pick(("E", 2), ("종이", 1)), ("봉투", CALC))
        self.assertEqual(self.pick(("A", 1), ("E", 1)), ("B-16", CALC))         # 단품 지정보다 작아지지 않는다
        self.assertEqual(self.pick(("D", 1)), ("B-34", CALC))
        self.assertEqual(self.pick(("A", 1), ("새것", 1))[1], UNKNOWN)
        self.assertIn("새것", self.b.pick(K(("새것", 1))).why)
        self.assertEqual(self.pick(("큰것", 1))[1], UNKNOWN)
        self.assertEqual(self.b.pick(None).label, "박스 확인")
        self.assertEqual(self.b.pick(K(("D", 1))).label, "B-34 추천")

    def test_many_pieces_is_fast(self):
        self.assertEqual(self.b.pick(K(("A", 500))).how, UNKNOWN)
        self.assertEqual(self.b.pick(K(("종이", 100), ("A", 1))).how, CALC)

    def test_packs(self):
        self.assertTrue(packs([(10, 10, 5)] * 2, (10, 10, 10)))
        self.assertFalse(packs([(10, 10, 5)] * 3, (10, 10, 10)))
        self.assertTrue(packs([(2, 9, 3)], (3, 2, 9)))

    def test_no_data_no_label(self):
        self.assertEqual(Boxes().label([LabelItem("", "x", 1, option_code="A")]), "")


class LabelTest(unittest.TestCase):
    def test_barcode_and_items_stay(self):
        from dataclasses import replace
        plain = fake_label(3)
        for name in ("B-16", "A-13-1 추천", "박스 확인"):
            a, b = render(plain, 203)[0], render(replace(plain, box=name), 203)[0]
            self.assertEqual(a.size, b.size)
            self.assertNotEqual(a.tobytes(), b.tobytes())
            bars = (0, 0, round(a.width * 0.6), round(a.height * 0.2))
            table = (0, round(a.height * 0.32), a.width, a.height)
            for area in (bars, table):
                self.assertEqual(a.crop(area).tobytes(), b.crop(area).tobytes())


class StoreBoxTest(StoreCase):
    def test_load_and_edit(self):
        with self.conn.cursor() as cur:
            self.assertFalse(ship_box.load(cur).ready)                          # 표가 없어도 멈추지 않는다
        self.run_sql("CREATE TABLE box_combinations (combo_key text PRIMARY KEY, box_name varchar NOT NULL, updated_at timestamp DEFAULT now());"
                     "CREATE TABLE products (product_code varchar PRIMARY KEY, width numeric NOT NULL DEFAULT 0, depth numeric NOT NULL DEFAULT 0, height numeric NOT NULL DEFAULT 0, updated_at timestamp DEFAULT now());"
                     "INSERT INTO box_combinations VALUES ('A*2', 'B-34', '2026-07-01'), ('A+A', 'B-16', '2026-08-01'); INSERT INTO products VALUES ('Z', 0, 0, 0)")

        def load(old=None):
            with self.conn, self.conn.cursor() as cur:
                return ship_box.load(cur, old)
        b = load()
        self.assertEqual((dict(b.fixed), dict(b.items)), ({K(("A", 2)): "B-16"}, {}))      # 나중에 고친 것
        self.assertIs(load(b), b)
        ship_box.set_combo(self.conn, K(("A", 2)), "C-14", "직원")
        ship_box.set_size(self.conn, "A", (1.0, 2.0, 3.5), "직원")
        c = load(b)
        self.assertEqual((c.fixed[K(("A", 2))], c.items["A"]), ("C-14", (1.0, 2.0, 3.5)))
        with self.assertRaisesRegex(StoreError, "표가 아직"):
            ship_box.set_box(self.conn, "B-99", (1, 1, 1), True, "직원")
        ship_schema.add_box(self.conn)
        self.assertEqual(load(c).sizes, ship_box.DEFAULT_SIZES)
        ship_box.set_box(self.conn, "B-99", (50, 50, 50), True, "직원")
        ship_box.set_box(self.conn, "B-16", (16, 12, 9), False, "직원")
        d = load(c)
        self.assertEqual((d.sizes["B-99"], "B-16" in d.sizes), ((50, 50, 50), False))
        self.assertEqual([r[0] for r in self.query("SELECT detail->>'old' FROM ship_event WHERE kind LIKE 'box%%' ORDER BY id")][:2], ["B-16", None])
        with self.assertRaisesRegex(RuntimeError, "이미 있는 표"):
            ship_schema.add_box(self.conn)


    def test_import(self):
        from openpyxl import Workbook

        import ship_box_import
        self.run_sql("CREATE TABLE box_combinations (combo_key text PRIMARY KEY, box_name varchar NOT NULL, updated_at timestamp DEFAULT now());"
                     "CREATE TABLE products (product_code varchar PRIMARY KEY, width numeric, depth numeric, height numeric, updated_at timestamp DEFAULT now());"
                     "INSERT INTO box_combinations VALUES ('A', 'C-14')")
        wb = Workbook()
        for row in (["상품명", "옵션코드", "가로(cm)", "세로(cm)", "높이(cm)", "사용박스"], ["가", "A", "1", 2, 3, "B-16"], ["나", " B ", None, None, None, "안전0"],
                    ["다", 880, 4, 5, 6, None], ["라", "A*2", 1, 1, 1, "B-16"], ["마", "D", 0, 1, 1, None], ["바", None, 1, 1, 1, "B-16"]):
            wb.active.append(row)
        path = os.path.join(tempfile.mkdtemp(), "a.xlsx")
        self.addCleanup(shutil.rmtree, os.path.dirname(path))
        wb.save(path)
        sizes, boxes, bad = ship_box_import.read(path)
        self.assertEqual((sizes, boxes, bad), ({"A": (1, 2, 3), "880": (4, 5, 6)}, {"A": "B-16", "B": "안전0"}, 2))
        self.assertEqual(ship_box_import.put(self.conn, sizes, boxes, "시험"), (2, 1))
        self.assertEqual(self.query("SELECT combo_key, box_name FROM box_combinations ORDER BY 1"), [("A", "C-14"), ("B", "안전0")])   # 있던 값은 그대로
        self.assertEqual(ship_box_import.put(self.conn, sizes, boxes, "시험"), (0, 0))


if __name__ == "__main__":
    unittest.main()
