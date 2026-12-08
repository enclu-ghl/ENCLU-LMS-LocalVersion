"""아마존 URL 관리 탭 (AX-20261208-02) — DB 함수·메시지 상자를 모의해 운영 DB에 붙지 않는다.

실행: 주문파일정리 프로그램 폴더에서  py -B -m unittest tests.test_amazon_url_tab -v
ASIN 값은 형식만 맞춘 가짜 값이다.
"""
import os
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = ""          # 혹시라도 실제 DB에 붙지 않게
import file_splitter_gui as fsg  # noqa: E402

A1, A2, A3 = "B000TEST01", "B000TEST02", "B000TEST03"
P = fsg.AMAZON_DP_PREFIX


class PureFunctions(unittest.TestCase):
    def test_normalize_and_valid(self):
        self.assertEqual(fsg.normalize_asin("  b000test01 "), A1)
        self.assertTrue(fsg.is_valid_asin(A1))
        for bad in ("", "B000TEST0", "B000TEST011", "B000-TEST1", "B000TEST0가", None):
            self.assertFalse(fsg.is_valid_asin(fsg.normalize_asin(bad)), bad)

    def test_url_for(self):
        self.assertEqual(fsg.amazon_url_for(" b000test01"), P + A1)
        self.assertIsNone(fsg.amazon_url_for("B000"))
        self.assertIsNone(fsg.amazon_url_for(""))

    def test_asin_from_url(self):
        self.assertEqual(fsg.asin_from_url(P + A1), A1)
        self.assertEqual(fsg.asin_from_url("amazon.co.jp/dp/" + A1 + "/"), A1)
        self.assertEqual(fsg.asin_from_url(P + A1 + "?th=1"), A1)
        self.assertEqual(fsg.asin_from_url("https://www.amazon.co.jp/gp/product/" + A1), A1)
        self.assertIsNone(fsg.asin_from_url(P + A1 + "X"))          # 11자리 이상이면 잘라 읽지 않음
        self.assertIsNone(fsg.asin_from_url(P + "B000"))
        self.assertIsNone(fsg.asin_from_url("https://example.com"))
        self.assertIsNone(fsg.asin_from_url(""))

    def test_format_warnings(self):
        self.assertEqual(fsg.amazon_format_warnings(A1, P + A1), [])
        self.assertEqual(fsg.amazon_format_warnings("", ""), [])
        self.assertEqual(len(fsg.amazon_format_warnings("B000", "")), 1)
        self.assertEqual(len(fsg.amazon_format_warnings(A1, P + A2)), 1)   # URL 속 ASIN 불일치

    def test_fill_missing_urls(self):
        rows = [{"hscode": "H1", "asin": A1, "url": ""},
                {"hscode": "H2", "asin": A2, "url": "https://custom/x"},
                {"hscode": "H3", "asin": "bad", "url": ""},
                {"hscode": "H4", "asin": "", "url": ""}]
        out, filled, invalid = fsg.fill_missing_amazon_urls(rows)
        self.assertEqual(out[0]["url"], P + A1)
        self.assertEqual(out[1]["url"], "https://custom/x")                # 명시 URL 보존
        self.assertEqual(out[2]["url"], "")
        self.assertEqual(filled, 1)
        self.assertEqual(invalid, [2])                                     # 빈 ASIN은 경고 안 함


@unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform == "win32", "화면 필요")
class TabWidget(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.data = [{"hscode": "H1", "asin": A1, "url": P + A1},
                     {"hscode": "H2", "asin": A2, "url": "https://custom/" + A2}]
        self.patches = [
            mock.patch.object(fsg, "load_amazon_url_map", side_effect=lambda: [dict(r) for r in self.data]),
            mock.patch.object(fsg, "add_amazon_url"),
            mock.patch.object(fsg, "update_amazon_url", return_value=1),
            mock.patch.object(fsg, "delete_amazon_url", return_value=1),
            mock.patch.object(fsg.messagebox, "showinfo"),
            mock.patch.object(fsg.messagebox, "showwarning"),
            mock.patch.object(fsg.messagebox, "showerror"),
            mock.patch.object(fsg.messagebox, "askyesno", return_value=True),
            mock.patch.object(fsg.AmazonUrlTab, "_poll", lambda self: None),
        ]
        self.m = {p.attribute: p.start() for p in self.patches}
        self.root = tk.Tk()
        self.root.withdraw()
        self.tab = fsg.AmazonUrlTab(self.root, on_change=lambda: None)
        self.tab.pack()
        self.pump()

    def tearDown(self):
        self.root.destroy()
        for p in self.patches:
            p.stop()

    def pump(self):
        for _ in range(5):
            self.root.update()

    def select(self, hscode):
        iid = next(i for i in self.tab.tree.get_children() if self.tab.tree.item(i, "values")[0] == hscode)
        self.tab.tree.selection_set(iid)
        self.pump()

    def form(self):
        return self.tab.hscode_var.get(), self.tab.asin_var.get(), self.tab.url_var.get()

    def test_poll_does_not_overwrite_typing(self):
        self.select("H1")
        self.assertEqual(self.form()[0], "H1")
        self.tab.hscode_var.set("NEW")
        for _ in range(3):
            self.tab.refresh()
            self.pump()
        self.assertEqual(self.form()[0], "NEW")
        self.select("H2")                                # 실제로 다른 행을 고르면 채운다
        self.assertEqual(self.form()[0], "H2")

    def test_clear_button_esc_and_empty_click(self):
        self.select("H1")
        self.tab.clear_form()
        self.pump()
        self.assertEqual(self.form(), ("", "", ""))
        self.assertEqual(self.tab.tree.selection(), ())
        self.select("H1")
        self.root.deiconify()
        self.tab.tree.focus_force()
        self.pump()
        self.tab.tree.event_generate("<Escape>")
        self.pump()
        self.assertEqual(self.form(), ("", "", ""))
        self.select("H1")
        with mock.patch.object(self.tab.tree, "identify_region", return_value="nothing"):
            self.tab._on_tree_click(mock.Mock(x=1, y=500))
        self.pump()
        self.assertEqual(self.tab.tree.selection(), ())
        self.select("H1")
        with mock.patch.object(self.tab.tree, "identify_region", return_value="heading"):
            self.tab._on_tree_click(mock.Mock(x=1, y=1))
        self.assertEqual(self.form()[0], "H1")           # 머리글 클릭은 해제 아님

    def test_add_success_popup_and_reset(self):
        self.select("H1")
        self.tab.hscode_var.set("H9")
        self.tab.asin_var.set(A3)
        self.tab.add_entry()
        self.pump()
        self.m["add_amazon_url"].assert_called_once_with("H9", A3, P + A3)
        self.assertIn("H9", self.m["showinfo"].call_args[0][1])
        self.assertEqual(self.form(), ("", "", ""))
        self.assertEqual(self.tab.tree.selection(), ())

    def test_add_failure_keeps_input(self):
        self.m["add_amazon_url"].side_effect = RuntimeError("dup")
        self.tab.hscode_var.set("H1")
        self.tab.asin_var.set(A3)
        self.tab.add_entry()
        self.m["showerror"].assert_called_once()
        self.m["showinfo"].assert_not_called()
        self.assertEqual(self.form()[0], "H1")

    def test_auto_url_and_manual_url_kept(self):
        self.tab.asin_var.set("b000test0")
        self.assertEqual(self.tab.url_var.get(), "")
        self.tab.asin_var.set("b000test03")
        self.assertEqual(self.tab.url_var.get(), P + A3)
        self.tab.asin_var.set(A2)                        # 자동 값이면 따라 바뀐다
        self.assertEqual(self.tab.url_var.get(), P + A2)
        self.tab.url_var.set("https://custom/manual")
        self.tab.asin_var.set(A1)                        # 손으로 고친 URL은 그대로
        self.assertEqual(self.tab.url_var.get(), "https://custom/manual")

    def test_selected_standard_row_follows_asin(self):
        self.select("H1")
        self.tab.asin_var.set(A3)
        self.assertEqual(self.tab.url_var.get(), P + A3)
        self.select("H2")                                # 비표준 URL 행은 ASIN 바꿔도 유지
        self.tab.asin_var.set(A3)
        self.assertEqual(self.tab.url_var.get(), "https://custom/" + A2)

    def test_paste_url_fills_empty_asin_only(self):
        self.tab.url_var.set(P + A1 + "?th=1")
        self.assertEqual(self.tab.asin_var.get(), A1)
        self.tab.clear_form()
        self.tab.asin_var.set(A2)
        self.tab.url_var.set(P + A1)
        self.assertEqual(self.tab.asin_var.get(), A2)    # 이미 있는 ASIN은 바꾸지 않음

    def test_format_warning_can_cancel(self):
        self.m["askyesno"].return_value = False
        self.tab.hscode_var.set("H9")
        self.tab.asin_var.set("BAD")
        self.tab.add_entry()
        self.m["add_amazon_url"].assert_not_called()
        self.assertEqual(self.form()[0], "H9")

    def test_update_success_and_zero_rows(self):
        self.select("H1")
        self.tab.hscode_var.set("H1B")
        self.tab.update_selected()
        self.m["update_amazon_url"].assert_called_once_with("H1", "H1B", A1, P + A1, expect=(A1, P + A1))
        msg = self.m["showinfo"].call_args[0][1]
        self.assertIn("H1", msg)
        self.assertIn("H1B", msg)
        self.m["showinfo"].reset_mock()
        self.m["update_amazon_url"].return_value = 0
        self.select("H2")
        self.tab.update_selected()
        self.m["showinfo"].assert_not_called()
        self.m["showwarning"].assert_called()

    def test_delete_confirm_success_zero(self):
        self.select("H1")
        self.m["askyesno"].return_value = False
        self.tab.delete_selected()
        self.m["delete_amazon_url"].assert_not_called()
        self.m["askyesno"].return_value = True
        self.tab.delete_selected()
        self.m["delete_amazon_url"].assert_called_once_with("H1")
        self.assertIn("H1", self.m["showinfo"].call_args[0][1])
        self.assertEqual(self.form(), ("", "", ""))
        self.m["delete_amazon_url"].return_value = 0
        self.m["showinfo"].reset_mock()
        self.select("H2")
        self.tab.delete_selected()
        self.m["showinfo"].assert_not_called()

    def test_conflict_with_other_pc(self):
        self.select("H1")
        self.data[0]["url"] = "https://other-pc/" + A1           # 손대기 전 다른 PC가 바꿈 → 최신 값으로 따라감
        self.tab.refresh()
        self.pump()
        self.assertEqual(self.form()[2], "https://other-pc/" + A1)
        self.tab.asin_var.set(A3)                                  # 고치는 중
        self.data[0]["url"] = "https://other-pc2/" + A1
        self.tab.refresh()
        self.pump()
        self.assertEqual(self.form()[1], A3)                       # 입력 보존
        self.m["update_amazon_url"].return_value = 0               # DB 비교에서 걸림
        self.tab.update_selected()
        self.assertEqual(self.m["update_amazon_url"].call_args.kwargs["expect"], (A1, "https://other-pc/" + A1))
        self.m["showinfo"].assert_not_called()
        self.assertIn("바뀜", self.m["showwarning"].call_args[0][0])
        self.assertEqual(self.form()[1], A3)
        self.m["update_amazon_url"].return_value = 1               # 확인 후 다시 누르면 최신 기준으로 저장
        self.tab.update_selected()
        self.assertEqual(self.m["update_amazon_url"].call_args.kwargs["expect"], (A1, "https://other-pc2/" + A1))

    def test_typing_url_char_by_char(self):
        url = P + A1 + "X"
        for i in range(len(P), len(url) + 1):
            self.tab.url_var.set(url[:i])
        self.assertEqual(self.tab.asin_var.get(), "")               # 11자리가 되면 자동 ASIN 해제
        self.tab.url_var.set(P + A1)
        self.assertEqual(self.tab.asin_var.get(), A1)

    def test_excel_overwrite_confirm(self):
        import pandas as pd
        df = pd.DataFrame({"HSCODE": ["H1", "H9"], "ASIN": [A3, A2], "URL": ["", ""]})
        with mock.patch.object(fsg.filedialog, "askopenfilename", return_value="x.xlsx"), \
                mock.patch.object(fsg, "read_wms_excel", return_value=df), \
                mock.patch.object(fsg, "bulk_upsert_amazon_urls", return_value=2) as up:
            self.m["askyesno"].return_value = False
            self.tab.import_excel()
            up.assert_not_called()
            self.assertIn("1건", self.m["askyesno"].call_args[0][1])
            self.m["askyesno"].return_value = True
            self.tab.import_excel()
            rows = up.call_args[0][0]
            self.assertEqual([r["url"] for r in rows], [P + A3, P + A2])
            self.assertIn("자동", self.m["showinfo"].call_args[0][1])
    def test_selected_row_deleted_elsewhere_keeps_input(self):
        self.select("H1")
        self.tab.asin_var.set(A3)
        self.data.pop(0)
        self.tab.refresh()
        self.pump()
        self.assertEqual(self.tab.tree.selection(), ())
        self.assertEqual(self.form()[1], A3)


if __name__ == "__main__":
    unittest.main()
