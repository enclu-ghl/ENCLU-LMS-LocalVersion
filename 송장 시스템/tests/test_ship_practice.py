import gc
import time
from dataclasses import replace
import tkinter as tk
import unittest
from unittest import mock

from PIL import ImageChops

import ship_practice
from ship_model import fake_label
from ship_render import FORMATS, render
from tests.temp_pg import PgCase
from tests.test_ship_store import bill, no


class PracticeTest(PgCase):
    def setUp(self):
        super().setUp()
        self.run_sql("DROP TABLE order_status_log")               # 연습 모드가 스스로 만든다
        self.server = mock.Mock(connect=lambda: self.pg.connect(self.db))

    def test_whole(self):
        """운영 DB 연결·실제 로그인을 막아 둔 채로 저장부터 출력까지 된다."""
        root, sheets = tk.Tk(), []
        root.withdraw()
        never = mock.Mock(side_effect=AssertionError("연습 모드가 운영 쪽을 부름"))
        try:
            with mock.patch("ship_main.connect", never), mock.patch("ship_main.ship_auth.login", never), mock.patch("ship_main.ship_auth.logout", never), \
                 mock.patch("ship_practice.connect", lambda: self.pg.connect(self.db)), mock.patch("ship_main.ship_print.queued", lambda n: 0), mock.patch("ship_main.load_papers", lambda: {"가짜": "90x60"}), mock.patch("ship_main.ship_print.list_printers", lambda: ["가짜"]), \
                 mock.patch("ship_main.open_sender", lambda p, f: (203, lambda pages, name: [sheets.append(x) for x in pages].__len__())), \
                 mock.patch("ship_main.messagebox"):
                m = ship_practice.Practice(root, self.server)

                def wait():
                    end = time.time() + 30
                    while (m.working or not m.q.empty()) and time.time() < end:
                        root.update()
                        time.sleep(0.01)
                    root.update()
                wait()
                m.save_files([bill(1), bill(2)], {"가": "A동"})
                wait()
                wait()
                self.assertEqual(m.tabs.index("current"), 1)          # 저장하면 출력 화면으로 넘어간다
                m.groups.selection_set(m.groups.get_children())
                m.start_print()
                wait()
                self.assertEqual(len(sheets), 3)
                self.assertEqual(self.query("SELECT tracking_no, status FROM ship_print_log ORDER BY id"), [(no(1), "sent"), (no(2), "sent")])
                m.close()
                end = time.time() + 20
                while m.working and time.time() < end:
                    root.update()
                    time.sleep(0.01)
                never.assert_not_called()
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass
            m = root = None
            gc.collect()

    def test_stamp(self):
        page = render(fake_label(3), 203)[0]
        got = next(ship_practice.stamp([page], 203))
        self.assertNotEqual(got.tobytes(), page.tobytes())
        box = (0, 0, page.width, round(page.height * 0.85))           # 상품 표와 바코드는 가리지 않는다
        self.assertEqual(got.crop(box).tobytes(), page.crop(box).tobytes())

    def test_stamp_hides_nothing(self):                                 # 장 번호·날짜 글자를 덮지 않는다
        for paper in ("90x60", "100x80", "100x150"):
            pages = render(replace(fake_label(30), seq=99999), 203, FORMATS[paper])
            self.assertGreater(len(pages), 1)
            pages.append(render(fake_label(1), 203, FORMATS[paper])[0])
            for page, got in zip(pages, ship_practice.stamp(pages, 203)):
                page, got = page.convert("L"), got.convert("L")
                box = ImageChops.difference(page, got).getbbox()       # 안 찍혔으면 None이라 실패한다
                with self.subTest(paper=paper):
                    self.assertIsNotNone(box)
                    self.assertEqual(page.crop(box).getextrema(), (255, 255))      # 찍은 자리는 원래 빈칸


if __name__ == "__main__":
    unittest.main()
