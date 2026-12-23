import gc
import threading
import time
import tkinter as tk
import unittest
from unittest import mock

import ship_main
import ship_store as store
from ship_auth import SessionEnded
from ship_print import PrintError
from tests.test_ship_store import StoreCase, bill, no


class FakeSession:
    name = "시험 직원"

    def __init__(self, leader=False):
        self.leader = leader

    def is_leader(self, cur):
        return self.leader

    ended = False

    def verify(self, conn):
        if self.ended:
            raise SessionEnded("로그인이 끝났습니다. 다시 들어와 주세요.")


class MainTest(StoreCase):
    """가짜 로그인·가짜 프린터·임시 DB로 화면을 끝까지 눌러 본다."""

    def setUp(self):
        super().setUp()
        self.sheets, self.asked, self.answer, self.broken = [], [], True, False
        self.papers = {"가짜 프린터": "90x60"}
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"화면을 띄울 수 없음: {e}")
        self.root.withdraw()

        def ask(title, text, **kw):
            self.asked.append((title, text))
            return self.answer

        def send(pages, name):
            if self.broken:
                raise PrintError("프린터가 꺼져 있습니다")
            got = list(pages)
            self.sheets += got
            return len(got)
        login = mock.Mock(side_effect=lambda conn, code: FakeSession(code == "팀장"))
        for target, value in (("connect", self.connect_db), ("open_sender", lambda p, paper: (203, send)), ("load_papers", lambda: dict(self.papers)),
                              ("save_paper", lambda p, paper: self.papers.update({p: paper})), ("ship_auth.login", login), ("ship_auth.logout", mock.Mock()),
                              ("ship_print.list_printers", lambda: ["가짜 프린터"]), ("messagebox.askyesno", ask), ("messagebox.askokcancel", ask),
                              ("messagebox.showwarning", ask)):
            p = mock.patch(f"ship_main.{target}", value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.close)
        self.m = ship_main.Main(self.root)

    def connect_db(self):
        return self.pg.connect(self.db)

    def close(self):
        self.wait()
        self.root.destroy()
        self.m = self.root = None
        gc.collect()

    def wait(self):
        end = time.time() + 30
        while (self.m.working or not self.m.q.empty()) and time.time() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.m.working)
        self.root.update()

    def enter(self, code="직원"):
        self.m.code.insert(0, code)
        self.m.do_login()
        self.wait()

    def show_print(self):
        self.m.refresh()
        self.wait()
        self.m.p_printer.set("가짜 프린터")
        self.m.groups.selection_set(self.m.groups.get_children())
        self.root.update()

    def labels(self):
        return self.query("SELECT tracking_no, kind, unconfirmed FROM ship_print_log ORDER BY id")

    def test_batch(self):
        self.save(bill(1), bill(2, "나"), bill(3), bill(4), bill(5))
        self.wms(1), self.wms(2), self.wms(3, "배송전 부분 취소"), self.wms(4, hold=True)
        self.enter()
        self.show_print()
        self.assertEqual({self.m.odd.item(i, "values")[1] for i in self.m.odd.get_children()}, {no(3), no(4)})
        self.assertIn("뽑을 송장 2건 · 확인 전 1건 제외", self.m.p_text.get())
        self.wms(1, "배송전 전체 취소")                          # 화면을 띄운 뒤 취소됨(일부 줄)
        self.m.start_print()
        self.wait()
        self.assertEqual(self.labels(), [(no(2), "first", False)])
        self.assertEqual(len(self.sheets), 2)                    # 구분지 + 라벨
        self.assertIsNone(self.m.control)
        self.m.include.set(True)
        self.m.groups.selection_set(self.m.groups.get_children())
        self.m.start_print()
        self.wait()
        self.assertEqual(self.labels()[1:], [(no(5), "first", True)])

    def test_filter_and_limit(self):
        self.save(*[bill(n, loc="B-1" if n > 6 else "A-1") for n in range(1, 11)])
        for n in range(1, 11):
            self.wms(n)
        self.enter()
        self.show_print()
        self.m.cond["로케이션"].set("a-")
        self.m.start_print()                                     # 적었지만 적용하지 않은 조건
        self.assertIn("다시 고르고", self.m.p_text.get())
        self.assertEqual(self.sheets, [])
        self.m.groups.selection_set(self.m.groups.get_children())
        self.m.limit.set("5")
        self.root.update()
        self.assertEqual(self.m.p_text.get(), "뽑을 송장 6건 중 앞에서 5건")
        self.m.start_print()
        self.wait()
        self.assertIn("송장 5건", self.asked[-1][1])
        self.assertEqual([n for n, _, _ in self.labels()], [no(n) for n in range(1, 6)])
        self.assertEqual(self.m.cond["로케이션"].get(), "a-")       # 새로 고쳐도 조건은 남는다
        self.assertEqual([s.waybill.tracking_no for s in self.m.shown], [no(6)])

    def test_bad_condition_prints_nothing(self):
        self.save(bill(1))
        self.wms(1)
        self.enter()
        self.show_print()
        for var, bad in ((self.m.cond["총수량"], "많이"), (self.m.limit, "0"), (self.m.limit, "다섯")):
            var.set(bad)
            self.m.start_print()
            var.set("")
        self.m.cond["총수량"].set("5-2")
        self.m.apply_filter()
        self.assertEqual(self.m.groups.get_children(), ())
        self.wait()
        self.assertEqual((self.sheets, self.labels()), ([], []))
        self.m.clear_filter()
        self.assertEqual(len(self.m.groups.get_children()), 1)

    def test_not_confirmed(self):
        self.save(bill(1))
        self.wms(1)
        self.enter()
        self.show_print()
        self.answer = False
        self.m.start_print()
        self.wait()
        self.assertEqual((self.asked[-1][0], self.sheets, self.labels()), ("출력 확인", [], []))

    def test_reregistered_after_screen_opened(self):              # 화면을 띄운 뒤 같은 주문이 새 송장번호로 들어옴
        self.save(bill(1, orders=("77",)), bill(2))
        self.wms(1), self.wms(2)
        self.enter()
        self.show_print()
        self.save(bill(3, orders=("77",)))
        self.m.start_print()
        self.wait()
        self.assertEqual(self.labels(), [(no(2), "first", False)])

    def test_printer_error_then_resume(self):
        self.save(bill(1), bill(2))
        self.wms(1), self.wms(2)
        self.enter()
        self.show_print()
        self.broken = True
        self.m.start_print()
        self.wait()
        self.assertEqual(self.sheets, [])
        job = self.m.jobs.get_children()[0]
        self.assertEqual(self.m.jobs.item(job, "values")[2:6], ("멈춤", "2", "0", "2"))
        self.broken = False
        self.m.start_resume()
        self.assertIn("묶음을 고르고", self.m.p_text.get())        # 번호를 안 넣으면 안 뽑는다
        self.m.jobs.selection_set(job)
        self.m.last_no.insert(0, "0")
        self.m.start_resume()
        self.wait()
        self.assertEqual([k for _, k, _ in self.labels()], ["first", "first", "resume", "resume"])
        self.assertEqual(self.m.jobs.item(self.m.jobs.get_children()[0], "values")[2:6], ("끝", "2", "2", "0"))

    def test_reprint(self):
        self.save(bill(1), bill(2))
        self.wms(1), self.wms(2, hold=True)
        self.enter()
        self.m.r_printer.set("가짜 프린터")
        self.m.scan.insert(0, "ㅏ" + no(1)[1:])                   # 한글 입력 상태의 스캐너
        self.m.look_up()
        self.wait()
        self.assertEqual(self.m.one_btn.cget("text"), "처음 출력")
        self.m.start_one()
        self.wait()
        self.assertEqual(self.m.one_btn.cget("text"), "재출력")
        self.m.start_one()                                       # 사유 없이 누름
        self.assertEqual((self.asked[-1][0], len(self.labels())), ("재출력 사유", 1))
        self.m.reason.set("박스 변경")
        self.m.start_one()
        self.wait()
        self.assertIn("재출력 1회", self.m.one_text.get())
        self.m.refresh_log()
        self.wait()
        self.assertIn("재출력 1건  ·  박스 변경 1", self.m.log_text.get())
        self.m.look_up(no(2))
        self.wait()
        self.assertEqual(str(self.m.one_btn.cget("state")), "disabled")    # 보류 송장은 처음 출력 불가
        self.m.look_up("K9999999999999")
        self.wait()
        self.assertIn("저장된 송장이 아닙니다", self.m.one_text.get())

    def test_late_answer_does_not_replace_newer_scan(self):
        self.save(bill(1), bill(2))
        self.enter()
        real, gate = store.load_saved, threading.Event()

        def slow(cur, numbers):
            numbers = list(numbers)
            if numbers == [no(1)]:
                gate.wait(20)
            return real(cur, numbers)
        with mock.patch("ship_main.store.load_saved", slow):
            self.m.look_up(no(1))
            self.m.look_up(no(2))
            end = time.time() + 20
            while self.m.one is None and time.time() < end:
                self.root.update()
                time.sleep(0.01)
            gate.set()
            self.wait()
        self.assertEqual(self.m.one[0].waybill.tracking_no, no(2))
        self.assertIn(no(2), self.m.one_text.get())

    def test_state_changed_after_scan(self):
        self.save(bill(1))
        self.wms(1)
        self.enter()
        self.m.r_printer.set("가짜 프린터")
        self.m.look_up(no(1))
        self.wait()
        self.wms(1, hold=True)
        self.m.start_one()
        self.wait()
        self.assertEqual((self.sheets, self.labels()), ([], []))
        self.assertIn("상태가 바뀌었습니다", self.m.one_text.get())

    def test_session_ended(self):
        self.save(bill(1))
        self.wms(1)
        self.enter()
        self.show_print()
        self.m.session.ended = True
        self.m.start_print()
        self.wait()
        self.assertEqual((self.sheets, self.labels(), self.m.session, self.m.control), ([], [], None, None))
        self.assertIn("로그인이 끝났습니다", self.m.status.get())
        self.enter()                                             # 다시 들어올 수 있다
        self.show_print()
        self.m.start_print()
        self.wait()
        self.assertEqual(len(self.labels()), 1)

    def test_many_rows(self):                                    # 막힌 송장이 많아도 목록은 일부만 그린다
        self.save(*[bill(n) for n in range(1, 701)])
        self.run_sql("INSERT INTO order_status_log (invoice_no, status, cs_status) SELECT tracking_no, '배송', '정상' FROM ship_waybill")
        self.enter()
        self.show_print()
        self.assertEqual(len(self.m.odd.get_children()), ship_main.ODD_ROWS)
        self.assertIn("700건", self.m.odd_title.get())

    def test_new_paper_prints_one_first(self):
        self.save(bill(1))
        self.wms(1)
        self.enter()
        self.show_print()
        self.m.p_paper.set("100x80")
        self.m.start_print()
        self.wait()
        self.assertEqual((len(self.sheets), [t for t, _ in self.asked], self.papers), (3, ["출력 확인", "용지 확인", "용지 확인"], {"가짜 프린터": "100x80"}))

    def test_paper_refused(self):
        self.save(bill(1))
        self.wms(1)
        self.enter()
        self.show_print()
        self.m.p_paper.set("100x80")
        self.answer = False
        self.m.start_print()
        self.wait()
        self.assertEqual((self.sheets, self.labels()), ([], []))

    def test_exclude_only_leader(self):
        self.save(bill(1))
        self.enter()
        self.m.look_up(no(1))
        self.wait()
        self.assertFalse(self.m.exclude_btn.winfo_manager())
        self.m.toggle_exclude()                                  # 단추를 숨기는 것과 별개로 저장할 때도 막힌다
        self.wait()
        self.assertIn("마스터와 팀장만", self.m.one_text.get())

    def test_exclude_leader(self):
        self.save(bill(1))
        self.enter("팀장")
        self.m.look_up(no(1))
        self.wait()
        self.m.toggle_exclude()
        self.wait()
        self.assertIn("기록 제외됨", self.m.one_text.get())
        self.assertEqual(self.m.exclude_btn.cget("text"), "제외 되돌리기")

    def test_save_from_files(self):
        self.enter()
        self.m.save_files([bill(1)], {"가": "A동"})
        self.wait()
        self.assertIn("새 송장 1건", self.m.status.get())
        store.claim_one(self.conn, no(1), None, "가짜", "90x60", "location", "PC", "시험")
        self.m.save_files([bill(1, loc="Z-1")], {"가": "A동"})
        self.wait()
        self.assertEqual(self.asked[-1][0], "이미 뽑은 송장")
        self.assertIn("A-1 가짜 크림 1개 → Z-1 가짜 크림 1개", self.asked[-1][1])
        self.assertIn("내용 바뀜 1건", self.m.status.get())

    def test_close_while_printing(self):
        self.enter()
        self.m.control = ship_main.Control()
        self.m.close()
        self.assertEqual(self.asked[-1][0], "출력 중")
        self.assertTrue(self.root.winfo_exists())
        self.m.control = None


class LoginTest(StoreCase):
    def test_no_tables(self):
        self.run_sql("DROP TABLE ship_event")
        root = tk.Tk()
        root.withdraw()
        try:
            with mock.patch("ship_main.connect", lambda: self.pg.connect(self.db)), mock.patch("ship_main.ship_auth.login") as login:
                m = ship_main.Main(root)
                m.do_login()
                end = time.time() + 20
                while m.working and time.time() < end:
                    root.update()
                    time.sleep(0.01)
                self.assertIn("표가 아직", m.status.get())
                login.assert_not_called()
        finally:
            root.destroy()
            m = root = None
            gc.collect()


if __name__ == "__main__":
    unittest.main()
