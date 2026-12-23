import gc
import tempfile
import threading
import time
import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import ship_main
import ship_store as store
from ship_auth import SessionEnded
from ship_model import LabelItem
from ship_print import PrintError
from tests.test_ship_store import StoreCase, bill, no


REAL_LOAD, REAL_SAVE = ship_main.load_order, ship_main.save_order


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
        self.papers, self.orders = {"가짜 프린터": "90x60"}, {"order": ["single", "location"], "items": ["location"]}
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
                              ("save_paper", lambda p, paper: self.papers.update({p: paper})), ("load_order", lambda: self.orders),
                              ("save_order", lambda o, i: self.orders.update(order=o, items=i)), ("ship_auth.login", login), ("ship_auth.logout", mock.Mock()),
                              ("ship_print.list_printers", lambda: ["가짜 프린터"]), ("ship_print.queued", lambda name: 0), ("messagebox.askyesno", ask), ("messagebox.askokcancel", ask),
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

    def test_order(self):
        two = [LabelItem("C-1", "가짜 토너", 2, False, "C2")]
        self.save(bill(1, loc="A-1"), bill(2, items=two), bill(3, loc="B-1", orders=("7", "8")), bill(4, loc="A-2"))
        for n in range(1, 5):
            self.wms(n)
        self.enter()
        self.show_print()

        def shown():
            self.m.preview_order()
            got = [self.m.order_list.item(i, "values")[5] for i in self.m.order_list.get_children()]
            self.m.order_win.destroy()
            return got
        self.assertEqual(shown(), ["A-1", "A-2", "C-1", "B-1"])
        for var, name in zip(self.m.p_order, ("합포 먼저", "2개 이상 먼저", "로케이션순")):
            var.set(name)
        self.m.p_sort[0].set("본품 먼저")
        self.m.p_sort[1].set("수량 많은 순")
        self.m.limit.set("3")
        self.assertEqual(shown(), ["B-1", "C-1", "A-1"])
        self.m.start_print()
        self.wait()
        self.assertIn("순서: 합포 먼저 → 2개 이상 먼저 → 로케이션순", self.asked[-1][1])
        self.assertEqual(self.query("SELECT tracking_no, seq FROM ship_print_log ORDER BY seq"), [(no(3), 1), (no(2), 2), (no(1), 3)])     # '앞에서 3건'도 고른 순서로 센다
        self.assertEqual(self.query("SELECT item_sort FROM ship_print_job"), [("main_first+qty",)])
        self.assertEqual(self.orders, {"order": ["combined", "multi", "location"], "items": ["main_first", "qty"]})

    def test_batches(self):
        early, late = datetime(2026, 12, 23, 9, 14), datetime(2026, 12, 23, 9, 41)
        bills = [bill(n, loc=f"A-{9 - n}") for n in range(1, 6)]
        for w in bills:
            w.registered = late if w.tracking_no in (no(1), no(3)) else early
        self.save(*bills)
        for n in range(1, 6):
            self.wms(n)
        self.enter()
        self.show_print()
        rows = [self.m.groups.item(i, "values")[3:7] for i in self.m.groups.get_children()]
        self.assertEqual(rows, [("12-23 09:14", "", "단품", "3"), ("12-23 09:41", "", "단품", "2")])
        self.m.groups.selection_set(self.m.groups.get_children()[1])
        self.m.name_batch("싱글")
        self.wait()
        second = self.m.groups.get_children()[1]
        self.assertEqual(self.m.groups.item(second, "values")[4], "싱글")
        self.assertEqual(self.query("SELECT tracking_no FROM ship_waybill WHERE batch = '싱글' ORDER BY 1"), [(no(1),), (no(3),)])
        self.m.groups.selection_set(second)                      # 하나만 따로
        self.m.start_print()
        self.wait()
        self.assertEqual(self.query("SELECT tracking_no FROM ship_print_log ORDER BY seq"), [(no(3),), (no(1),)])

    def test_order_file(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("ship_main.ORDER_FILE", Path(d) / "o.json"):
            default = {"order": ["single", "location"], "items": ["location"]}
            self.assertEqual(REAL_LOAD(), default)
            REAL_SAVE(["multi"], ["qty", "name"])
            self.assertEqual(REAL_LOAD(), {"order": ["multi"], "items": ["qty", "name"]})
            for bad in ("[]", "{", '{"order": ["모름"], "items": []}', '{"order": 3}'):
                ship_main.ORDER_FILE.write_text(bad, encoding="utf-8")
                self.assertEqual(REAL_LOAD(), default)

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
        self.assertIn("묶음을 고르고", self.m.status.get())        # 번호를 안 넣으면 안 뽑는다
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
        self.assertEqual(self.m.one_btn.cget("text"), "이 송장 처음 출력")
        self.m.start_one()
        self.wait()
        self.assertEqual(self.m.one_btn.cget("text"), "이 송장만 재출력")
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

    def test_many_reprint(self):
        self.save(*[bill(n) for n in range(1, 7)])
        for n in range(1, 7):
            self.wms(n)
        self.enter()
        self.show_print()
        self.m.limit.set("5")
        self.m.start_print()
        self.wait()
        self.wms(4, status="배송")                                # 이미 배송 처리된 송장은 한꺼번에 안 나온다
        self.m.jobs.selection_set(self.m.jobs.get_children()[0])
        self.m.from_no.insert(0, "2")
        self.m.to_no.insert(0, "4")
        self.m.pick_range()
        self.wait()
        self.m.add_text(f"{no(5)}\t다른 칸\n{no(6)} {no(5)} {no(99)}")
        self.wait()
        self.assertIn(no(99), self.m.status.get())
        self.assertEqual({n: self.m._together(r) for n, r in self.m.r_rows.items()}, {no(2): True, no(3): True, no(4): False, no(5): True, no(6): False})
        self.m.r_printer.set("가짜 프린터")
        before = len(self.sheets)
        self.m.start_many()                                       # 사유 없이
        self.assertEqual((self.asked[-1][0], len(self.sheets)), ("재출력 사유", before))
        self.m.reason.set("송장 파손")
        self.m.start_many()
        self.wait()
        self.assertEqual([(n, k) for n, k, _ in self.labels()][5:], [(no(2), "reprint"), (no(3), "reprint"), (no(5), "reprint")])
        self.assertEqual(len(self.sheets), before + 3)
        self.assertEqual((set(self.m.r_rows), self.m.reason.get()), ({no(4), no(6)}, ""))
        self.m.drop_rows(list(self.m.r_rows))
        self.assertEqual(self.m.r_list.get_children(), ())

    def test_scans_pile_up(self):
        self.save(bill(1), bill(2))
        self.enter()
        for n in (1, 2, 1):
            self.m.look_up(no(n))
            self.wait()
        self.assertEqual(self.m.r_list.get_children(), (no(1), no(2)))
        self.assertEqual(self.m.one[0].waybill.tracking_no, no(1))

    def test_nothing_printable_tells_why(self):
        self.save(bill(1))
        self.wms(1, status="배송")
        self.enter()
        self.show_print()
        self.assertIn("'확인할 송장' 화면", self.m.p_text.get())
        self.assertEqual([self.m.badges[n].cget("text") for n in (1, 4)], ["", "1"])
        self.m.toggle_more()
        self.assertTrue(self.m.more.winfo_manager())

    def box_data(self):
        self.run_sql("CREATE TABLE box_combinations (combo_key text PRIMARY KEY, box_name text NOT NULL, updated_at timestamp DEFAULT now());"
                     "CREATE TABLE products (product_code text PRIMARY KEY, width numeric, depth numeric, height numeric, updated_at timestamp DEFAULT now());"
                     "INSERT INTO box_combinations VALUES ('다른것', 'B-34')")

    def test_box_page(self):
        self.box_data()
        self.save(bill(1), bill(2), bill(3))
        self.enter()
        page = self.m.box_page
        self.assertEqual(self.m.badges[6].cget("text"), "3")
        row = page.tree.get_children()[0]
        self.assertEqual(page.tree.item(row, "values")[:2], ("박스 확인", "3"))
        page.tree.selection_set(row)
        self.root.update()
        page.save_size()                                         # 크기 없이
        self.assertIn("숫자", self.m.status.get())
        for e in page.size:
            e.insert(0, "8")
        page.save_size()
        self.wait()
        self.assertEqual((self.m.badges[6].cget("text"), page.tree.get_children()), ("", ()))
        page.show_state.set("")
        page.fill()
        self.assertEqual(page.tree.item(page.tree.get_children()[0], "values")[0], "계산 추천")
        page.tree.selection_set(page.tree.get_children()[0])
        self.root.update()
        page.name.set("B-34")
        page.save_combo()
        self.wait()
        self.assertEqual(page.tree.item(page.tree.get_children()[0], "values")[0:3:2], ("지정됨", "B-34"))
        self.assertEqual(self.query("SELECT kind, actor FROM ship_event WHERE kind LIKE 'box%%' ORDER BY id"), [("box_product", "시험 직원"), ("box_combo", "시험 직원")])
        page.open_sizes()
        page.win_entries[0].insert(0, "B-99")
        for e in page.win_entries[1:]:
            e.insert(0, "50")
        page.win_save(True)
        self.wait()
        self.assertIn("표가 아직", self.m.status.get())           # 규격 표가 없으면 알린다

    def test_box_change_reprint(self):
        self.box_data()
        self.save(bill(1), bill(2))
        self.wms(1), self.wms(2)
        store.claim_one(self.conn, no(1), None, "가짜", "90x60", "location", "PC", "시험")
        self.enter()
        self.m.r_printer.set("가짜 프린터")
        self.m.look_up(no(1))
        self.wait()
        self.assertIn("박스: 박스 확인", self.m.one_text.get())
        self.m.reason.set("박스 변경")
        self.m.start_one()                                       # 바꿀 박스를 안 고름
        self.assertEqual((self.asked[-1][0], self.sheets), ("박스 변경", []))
        self.m.r_box.set("B-53")
        self.m.start_one()
        self.wait()
        self.assertEqual((len(self.sheets), self.m.box.label(bill(2).items)), (1, "B-53"))    # 같은 조합의 다른 송장에도 쓰인다

    def test_find_by_order(self):
        self.save(bill(1, orders=("777",)), bill(2, orders=("888", "999")))
        self.enter()
        self.m.find.insert(0, "999")
        self.m.search_top()
        self.wait()
        self.assertEqual((self.m.tabs.index("current"), self.m.one[0].waybill.tracking_no), (3, no(2)))
        self.m.find.insert(0, "12345")
        self.m.search_top()
        self.wait()
        self.assertIn("번호가 아닙니다", self.m.one_text.get())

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
