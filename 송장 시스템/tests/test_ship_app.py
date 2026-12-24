import gc
import time
import tkinter as tk
import unittest
from datetime import date
from unittest import mock

import ship_app
from ship_app import App
from ship_db import DbError, Maps
from ship_upload import HEADER
from tests.fake_files import kse_row, order_row, save_xlsx
from tests.test_ship_files import FileCase
from tests.test_ship_upload import row as upload_row


class AppTest(FileCase):
    def setUp(self):
        super().setUp()
        self.saved = {}
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"화면을 띄울 수 없음: {e}")
        self.root.withdraw()
        for target, value in (("load_maps", mock.Mock(side_effect=DbError("연결 없음"))),        # 시험은 운영 DB에 닿지 않는다
                              ("load_choices", lambda: dict(self.saved)), ("save_choices", self.saved.update)):
            patch = mock.patch(f"ship_app.{target}", value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.close)
        self.app = App(self.root)

    def close(self):
        self.root.destroy()
        self.app = self.root = None
        gc.collect()          # 닫은 창을 다음 시험의 파일 읽기 스레드가 치우면 Tcl이 죽는다

    def open(self, *paths):
        self.app.open_files(paths)
        end = time.time() + 20
        while self.app.busy and time.time() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app.busy)

    def rows(self):
        return [self.app.tree.item(i, "values") for i in self.app.tree.get_children()]

    def fake(self):
        return (self.kse(kse_row(1), kse_row(2, order="0000000002"),
                         kse_row(3, "K0000000000002", "0000000003", "000000002", pack="[A-1] ◀샘플▶ 팩(1)"),
                         kse_row(4, "X1", "0000000004", "000000003")),
                self.orders(order_row(), order_row(order="0000000009")))

    def test_flow(self):
        app = self.app
        self.open(*self.fake())
        self.assertIn("송장 3   단품 2   합포 1", app.summary.get())
        self.assertIn("막음 1", app.summary.get())
        self.assertEqual(len(app.missing.get_children()), 1)
        app.filter.set("합포")
        app.fill_list()
        self.assertEqual([str(r[1]) for r in self.rows()], ["K0000000000001"])
        app.filter.set("전체")
        app.find.set("0000000003")
        app.fill_list()
        self.assertEqual([str(r[1]) for r in self.rows()], ["K0000000000002"])
        app.find.set("")
        app.fill_list()
        for iid, pages in (("0", 1), ("2", 0)):               # 정상은 라벨, 막힌 송장은 이유만
            app.tree.selection_set(iid)
            app.on_select(None)
            self.assertEqual(len(app.pages), pages)
        self.assertIn("출력할 수 없는", app.canvas.cget("text"))
        gift = next(i for i in app.gift_sets if app.gifts.item(i, "text") == "팩")
        app.gifts.focus(gift)
        self.assertEqual([str(v) for v in app.gifts.item(gift, "values")], ["1", "2"])
        for column, count in (("#1", 1), ("#2", 2)):            # 들어간 송장 / 빠진 송장
            with mock.patch.object(app.gifts, "identify_column", return_value=column):
                app.on_gift(mock.Mock(x=0))
            self.assertEqual(len(self.rows()), count)
        app.clear_only()
        self.assertEqual(len(self.rows()), 3)

    def test_failure_clears_old_result(self):                 # 실패했는데 지난 결과가 남아 있으면 착각한다
        self.open(*self.fake())
        self.open(self.orders(order_row(), name="only.xls"))
        self.assertIn("KSE 주문 파일(53열)을", self.app.status.get())
        self.assertEqual((self.rows(), self.app.summary.get(), self.app.result), ([], "", None))

    def test_channel_choice(self):
        ship_app.load_maps.side_effect = None
        ship_app.load_maps.return_value = Maps({"라쿠텐-가": "B동", "라쿠텐-나": "D동", "다른곳": "A동"}, {"C1": "S"}, date(2027, 1, 15))
        k = self.kse(kse_row(1, alias="라쿠텐", cart="000001-20270115-0000000001", 마켓="rakuten", pack="◀샘플▶ 팩(1)"))
        self.open(k)
        self.assertIn("빈 위치 1개를 피킹존 자료(2027-01-15)로 채움", self.app.status.get())
        self.assertIn("1건", self.app.ask_text.get())
        self.assertTrue(self.app.ask.winfo_manager())
        self.app.pick.current(1)
        self.app.choose_channel()
        self.assertEqual((self.saved, self.rows()[0][3]), ({"rakuten|라쿠텐|000001": "라쿠텐-나"}, "D동"))
        self.assertFalse(self.app.ask.winfo_manager())
        self.open(k)                                          # 다음 파일부터는 묻지 않는다
        self.assertFalse(self.app.ask.winfo_manager())

    def test_no_channel_does_not_block_the_rest(self):
        ship_app.load_maps.side_effect = None
        ship_app.load_maps.return_value = Maps({"가": "B동", "나": "D동"}, {}, None)
        k = self.kse(kse_row(1, alias="가"), kse_row(2, "K0000000000002", "0000000002", "000000002", alias=""))
        self.app.on_save = mock.Mock()
        self.open(k)
        with mock.patch("ship_app.messagebox.askyesno", return_value=False):
            self.app.save()
        self.app.on_save.assert_not_called()
        with mock.patch("ship_app.messagebox.askyesno", return_value=True) as ask:
            self.app.save()
        self.assertIn("K0000000000002", ask.call_args.args[1])
        self.assertEqual([w.tracking_no for w in self.app.on_save.call_args.args[0]], ["K0000000000001"])
        self.app.pick.current(1)                              # 직접 정하면 저장하지만 다음 파일까지 기억하지는 않는다
        self.app.choose_channel()
        self.app.save()
        self.assertEqual(len(self.app.on_save.call_args.args[0]), 2)
        self.assertEqual(self.saved, {})
        self.open(k)
        self.assertEqual(len(self.app.unknown), 1)

    def test_upload(self):
        self.open(self.kse(kse_row(1)), save_xlsx(self.dir / "l.xlsx", HEADER, [upload_row(1), upload_row(2, "K0000000000009", "2")]))
        self.app.upload()
        self.assertIn("송장 2건", self.app.status.get())
        self.assertIn("업로드 파일에만 있는 송장 1건", self.app.status.get())
        self.assertTrue((self.dir / "l_업로드.xlsx").exists())

    def test_without_orders(self):
        self.open(self.kse(kse_row(1)))
        self.assertIn("확인 안 함", self.app.summary.get())


if __name__ == "__main__":
    unittest.main()
