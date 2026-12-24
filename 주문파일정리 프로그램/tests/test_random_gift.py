"""큐텐 무작위 사은품 추가 (AX-20261222-01) — DB·메시지 상자를 모의해 운영 DB에 붙지 않는다.

실행: 주문파일정리 프로그램 폴더에서  py -B -m unittest tests.test_random_gift -v
주문번호·상품코드·상품명은 모두 가짜 값이다.
"""
import os
import pathlib
import sys
import tempfile
import tkinter as tk
import unittest
from unittest import mock

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = ""          # 혹시라도 실제 DB에 붙지 않게
import file_splitter_gui as fsg  # noqa: E402


def orders(*rows):
    """(주문번호, 장바구니번호, 수량, 판매자옵션코드)"""
    return pd.DataFrame([{"주문번호": o, "장바구니번호": c, "상품코드": f"상품{o}", "수량": q,
                          "옵션정보": "x", "판매자옵션코드": code, "주문일": "2026-12-22"}
                         for o, c, q, code in rows])


def gifts(*rows):
    """(주문번호, 주문상세번호, 상품명, 옵션명, 주문수량)"""
    return pd.DataFrame(rows, columns=["주문번호", "주문상세번호", "상품명", "옵션명", "주문수량"], dtype=str)


class AddRandomGifts(unittest.TestCase):
    def run_add(self, o, g):
        df, _, _ = fsg.clean_qoo10(o)
        return fsg.add_random_gifts(df, g)

    def codes(self, r):
        return r["df"]["판매자옵션코드"].tolist()

    def test_only_missing_random_is_appended(self):
        r = self.run_add(
            orders(("1", "C1", "1", "A+B"), ("2", "C1", "1", "Z")),
            gifts(("1", "C1", "본품", "A", "1"), ("1", "C1", "[사은품] 틴트 4종 (무작위)", "B", "1"),
                  ("1", "C1", "[사은품] 키링", "KEY", "1"), ("1", "C1", "[무작위] 블러시 G01", "R1", "1")))
        self.assertEqual(self.codes(r), ["A,B,R1", "Z"])
        self.assertEqual(r["added"], 1)
        self.assertEqual(r["skipped"], {("KEY", "[사은품] 키링"): 1})
        self.assertEqual(r["check"], [])

    def test_old_mark_is_not_random(self):
        """'[랜덤]'은 이제 붙이지 않고 로그 목록에만 나온다 (사용자, 2026-12-24)."""
        r = self.run_add(orders(("1", "C1", "1", "A")), gifts(("1", "C1", "[랜덤] 가", "R0", "1"), ("1", "C1", "[무작위] 나", "R1", "1")))
        self.assertEqual(self.codes(r), ["A,R1"])
        self.assertEqual(r["skipped"], {("R0", "[랜덤] 가"): 1})
        with self.assertRaisesRegex(ValueError, "무작위"):
            self.run_add(orders(("1", "C1", "1", "A")), gifts(("1", "C1", "[랜덤] 가", "R0", "1")))

    def test_random_same_as_purchased_code_is_still_added(self):
        for flip in (False, True):          # 파일 줄 순서와 무관
            lines = [("1", "C1", "파운데이션 3ml", "A", "1"), ("1", "C1", "[무작위] 파운데이션 3ml", "A", "1")]
            r = self.run_add(orders(("1", "C1", "1", "A")), gifts(*(lines[::-1] if flip else lines)))
            self.assertEqual(self.codes(r), ["A,A"])

    def test_blank_option_code_keeps_main_item(self):
        r = self.run_add(orders(("1", "C1", "1", "")), gifts(("1", "C1", "[무작위] 가", "R1", "1")))
        self.assertEqual(self.codes(r), ["상품1,R1"])

    def test_running_twice_adds_once(self):
        g = gifts(("1", "C1", "[무작위] 가", "R1", "1"))
        first = self.run_add(orders(("1", "C1", "1", "A")), g)
        second = fsg.add_random_gifts(first["df"], g)
        self.assertEqual(self.codes(second), ["A,R1"])
        self.assertEqual(second["added"], 0)

    def test_star_quantity_code_counts_as_present(self):
        r = self.run_add(orders(("1", "C1", "1", "R1*2")), gifts(("1", "C1", "[무작위] 가", "R1", "1")))
        self.assertEqual(self.codes(r), ["R1*2"])

    def test_quantity_mismatch_is_not_added_but_reported(self):
        r = self.run_add(orders(("1", "C1", "2", "A"), ("2", "C2", "2", "A")),
                         gifts(("1", "C1", "[무작위] 가", "R1", "1"), ("2", "C2", "[무작위] 가", "R1", "2")))
        self.assertEqual(self.codes(r), ["A", "A,R1"])
        self.assertEqual(len(r["check"]), 1)
        self.assertIn("1", r["check"][0])

    def test_merged_quantity_line_is_reported(self):
        # 산 상품과 무작위가 한 줄(수량 2)로 합쳐져 오면 조용히 넘기지 않는다
        r = self.run_add(orders(("1", "C1", "1", "A")), gifts(("1", "C1", "[무작위] 가", "A", "2")))
        self.assertEqual(self.codes(r), ["A"])
        self.assertEqual(len(r["check"]), 1)

    def test_unmatched_order_is_skipped(self):
        # 원본에 있는 주문에만 붙이고, 없는 주문은 넘긴다 (사용자, 2026-12-23)
        r = self.run_add(orders(("1", "C1", "1", "A"), ("2", "C2", "1", "B")),
                         gifts(("9", "C1", "[무작위] 가", "R9", "1"), ("1", "C9", "[무작위] 가", "R8", "1"),
                               ("2", "C2", "[무작위] 가", "R1", "1"), ("8", "C8", "[무작위] 가", "", "1")))
        self.assertEqual(self.codes(r), ["A", "B,R1"])
        self.assertEqual((r["added"], r["orders"], r["matched"]), (1, 1, 1))
        self.assertEqual(r["unmatched"], ["9", "1", "8"])
        self.assertEqual(r["check"], [])

    def test_nothing_matched_changes_nothing(self):
        r = self.run_add(orders(("1", "C1", "1", "A")), gifts(("9", "C9", "[무작위] 가", "R1", "1")))
        self.assertEqual(self.codes(r), ["A"])
        self.assertEqual((r["added"], r["matched"]), (0, 0))

    def test_unmatched_order_without_random_is_ignored(self):
        r = self.run_add(orders(("1", "C1", "1", "A")),
                         gifts(("1", "C1", "[무작위] 가", "R1", "1"), ("9", "C9", "본품", "Q", "1")))
        self.assertEqual(self.codes(r), ["A,R1"])

    def test_wrong_files_stop(self):
        o = orders(("1", "C1", "1", "A"))
        with self.assertRaisesRegex(ValueError, "사은품 파일"):
            self.run_add(o, o)
        with self.assertRaisesRegex(ValueError, "무작위"):
            self.run_add(o, gifts(("1", "C1", "본품", "A", "1")))

    def test_blank_gift_code_is_reported_and_others_are_added(self):
        r = self.run_add(orders(("1", "C1", "1", "A"), ("2", "C2", "1", "B")),
                         gifts(("1", "C1", "[무작위] 가", "", "1"), ("2", "C2", "[무작위] 가", "R1", "1")))
        self.assertEqual(self.codes(r), ["A", "B,R1"])
        self.assertEqual(len(r["check"]), 1)
        self.assertIn("옵션명", r["check"][0])

    def test_duplicate_order_row_is_reported_and_others_are_added(self):
        r = self.run_add(orders(("1", "C1", "1", "A"), ("1", "C1", "1", "B"), ("2", "C2", "1", "D")),
                         gifts(("1", "C1", "[무작위] 가", "R1", "1"), ("2", "C2", "[무작위] 가", "R1", "1")))
        self.assertEqual(self.codes(r), ["A", "B", "D,R1"])
        self.assertEqual(len(r["check"]), 1)
        self.assertIn("두 번 이상", r["check"][0])

    def test_large_partial_match(self):     # 원본 3,000건 중 절반만 사은품 파일에 있고, 없는 주문 3,000건이 섞임
        o = orders(*[(str(i), f"C{i // 2}", "1", f"A{i % 7}") for i in range(3000)])
        g = gifts(*[(str(i), f"C{i // 2}", "[무작위] 가", f"R{i % 5}", "1") for i in range(0, 6000, 2)])
        r = self.run_add(o, g)
        self.assertEqual(self.codes(r), [f"A{i % 7}" + (f",R{i % 5}" if i % 2 == 0 else "") for i in range(3000)])
        self.assertEqual((r["added"], len(r["unmatched"]), r["check"]), (1500, 1500, []))


class FakeApp:
    def __init__(self, out):
        self.settings = {"output_folder": out}

    def refresh_batch_tab(self):
        pass


class Screen(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for name, val in (("load_brands", ["브랜드"]), ("load_batch_codes", [])):
            p = mock.patch.object(fsg, name, return_value=val)
            p.start()
            self.addCleanup(p.stop)
        self.box = mock.patch.object(fsg, "messagebox").start()
        self.addCleanup(mock.patch.stopall)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.tab = fsg.OrderTab(self.root, FakeApp(self.dir.name))
        self.tab.pack()

    def save(self, name, df):
        path = os.path.join(self.dir.name, name)
        df.to_excel(path, index=False)
        return path

    def run_worker(self, mode, o, g):
        self.tab._single_threshold = 2
        self.tab._run_process_worker("큐텐", "브랜드", mode, self.save("o.xlsx", o), self.dir.name,
                                     gift_path=self.save("g.xlsx", g) if g is not None else "")
        self.root.update()

    def result(self, label):
        for f in os.listdir(self.dir.name):
            if f.endswith(f"_브랜드_{label}.xlsx"):
                return pd.read_excel(os.path.join(self.dir.name, f), dtype=str)["판매자옵션코드"].tolist()
        return None

    def test_row_shown_only_for_qoo10_when_checked(self):
        t = self.tab
        self.assertTrue(t.gift_check.winfo_manager())
        self.assertFalse(t.gift_file_row.winfo_manager())
        t.gift_on_var.set(True)
        t.on_gift_toggle()
        self.assertTrue(t.gift_file_row.winfo_manager())
        t.gift_path_var.set("x.xls")
        t.platform_var.set("라쿠텐")
        t.on_platform_change()
        self.assertFalse(t.gift_check.winfo_manager())
        self.assertFalse(t.gift_file_row.winfo_manager())
        self.assertFalse(t.gift_on_var.get())
        self.assertEqual(t.gift_path_var.get(), "")

    def test_checked_without_file_does_not_run(self):
        t = self.tab
        t.input_path_var.set("o.xls")
        t.gift_on_var.set(True)
        with mock.patch.object(fsg.threading, "Thread") as th:
            t.run_process()
        th.assert_not_called()
        self.box.showwarning.assert_called_once()

    def test_gift_path_is_passed_only_when_checked(self):
        t = self.tab
        t.input_path_var.set("o.xls")
        t.gift_path_var.set("g.xls")
        for on, want in ((True, "g.xls"), (False, "")):
            t.gift_on_var.set(on)
            with mock.patch.object(fsg.threading, "Thread") as th:
                t.run_process()
            self.assertEqual(th.call_args.kwargs["args"][-1], want)

    def test_split_after_adding(self):
        o = orders(("1", "C1", "1", "A"), ("2", "C1", "1", "B"), ("3", "C3", "1", "D"))
        g = gifts(("1", "C1", "[무작위] 가", "R1", "1"), ("3", "C3", "[무작위] 나", "R2", "1"))
        self.run_worker(fsg.MODES[1], o, g)
        self.assertEqual(self.result("합포"), ["A,R1", "B"])
        self.assertEqual(self.result("단품"), ["D,R2"])

    def test_without_gift_file_is_unchanged(self):
        self.run_worker(fsg.MODES[0], orders(("1", "C1", "1", "A+B")), None)
        self.assertEqual(self.result("정리"), ["A,B"])

    def test_partly_matched_saves_without_error(self):
        self.run_worker(fsg.MODES[0], orders(("1", "C1", "1", "A")),
                        gifts(("9", "C9", "[무작위] 가", "R1", "1"), ("1", "C1", "[무작위] 가", "R1", "1")))
        self.assertEqual(self.result("정리"), ["A,R1"])
        self.box.showerror.assert_not_called()
        self.box.showwarning.assert_not_called()

    def test_nothing_matched_saves_but_warns(self):   # 다른 날짜 파일을 고른 경우를 모르고 지나가지 않게
        self.run_worker(fsg.MODES[0], orders(("1", "C1", "1", "A")), gifts(("9", "C9", "[무작위] 가", "R1", "1")))
        self.assertEqual(self.result("정리"), ["A"])
        self.box.showerror.assert_not_called()
        self.box.showwarning.assert_called_once()

    def test_check_items_are_in_popup(self):
        self.run_worker(fsg.MODES[0], orders(("1", "C1", "2", "A")), gifts(("1", "C1", "[무작위] 가", "R1", "1")))
        self.assertIn("직접 확인", self.box.showwarning.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
