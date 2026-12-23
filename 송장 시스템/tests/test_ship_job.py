import subprocess
import sys
import textwrap
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import ship_job
import ship_store as store
from ship_job import Control, print_many, print_one, run_job
from ship_print import PrintError
from ship_store import StoreError
from tests.test_ship_store import StoreCase, bill, no


class JobTest(StoreCase):
    """라벨 그림 대신 무엇을 그렸는지 적어 두는 가짜 프린터로 순서와 기록을 확인한다."""

    def setUp(self):
        super().setUp()
        self.paper = []                                        # 종이로 나온 것: 순번 또는 구분지 이름
        for name, fake in (("render", lambda d, dpi, fmt: [("라벨", d.seq, d.tracking_no, d.reprint_count)]),
                           ("render_separator", lambda dong, brand, count, dpi, fmt: ("구분지", dong, brand, count))):
            p = mock.patch.object(ship_job, name, fake)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(ship_job, "BATCH", 3)
        p.start()
        self.addCleanup(p.stop)

    def send(self, pages, name):
        n = 0
        for page in pages:
            self.paper.append(page)
            n += 1
        return n

    def labels(self):
        return [p[1] for p in self.paper if p[0] == "라벨"]

    def test_all(self):
        self.save(*[bill(n, "가" if n < 5 else "나") for n in range(1, 9)])
        job, seen = self.job(*range(1, 9)), []
        r = run_job(self.conn, job, "시험", 203, self.send, progress=lambda a, b: seen.append((a, b)))
        self.assertEqual((r.sent, r.sheets, r.skipped, r.finished), (8, 10, [], True))
        self.assertEqual([p for p in self.paper if p[0] == "구분지"], [("구분지", "A동", "가", "4건"), ("구분지", "B동", "나", "4건")])
        self.assertEqual(self.labels(), list(range(1, 9)))
        self.assertEqual(seen, [(0, 8), (3, 8), (6, 8), (8, 8)])
        self.assertEqual(self.query("SELECT kind, status, count(*) FROM ship_print_log GROUP BY 1, 2"), [("first", "sent", 8)])
        self.assertEqual(self.cur(store.recent_jobs)[0][0].status, "done")
        self.assertEqual(self.cur(store.unprinted), [])

    def test_printer_fails_then_resume(self):
        self.save(*[bill(n) for n in range(1, 9)])
        job, calls = self.job(*range(1, 9)), []

        def broken(pages, name):
            calls.append(name)
            if len(calls) == 2:                                # 둘째 묶음에서 한 장만 나오고 멈춤
                self.paper.append(next(iter(pages)))
                raise PrintError("1장을 보낸 뒤 멈췄습니다")
            return self.send(pages, name)
        with self.assertRaises(PrintError):
            run_job(self.conn, job, "시험", 203, broken)
        self.assertEqual(self.labels(), [1, 2, 3, 4])
        (j, sent, unsure), = self.cur(store.recent_jobs)
        self.assertEqual((j.status, sent, unsure), ("stopped", 3, 3))
        r = run_job(self.conn, job, "시험", 203, self.send, after=4)
        self.assertEqual(self.labels(), list(range(1, 9)))      # 빠짐도 겹침도 없다
        self.assertEqual((r.sent, r.finished), (4, True))
        self.assertEqual(self.query("SELECT seq, kind FROM ship_print_log WHERE id > 6 ORDER BY seq"),
                         [(5, "resume"), (6, "resume"), (7, "first"), (8, "first")])
        self.assertEqual(self.query("SELECT count(*) FROM ship_print_log WHERE counted"), [(0,)])     # 이어 뽑기는 횟수에 안 센다
        self.assertEqual(sum(p[0] == "구분지" for p in self.paper), 1)

    def test_jam_found_after_done(self):
        self.save(*[bill(n) for n in range(1, 6)])
        job = self.job(*range(1, 6))
        run_job(self.conn, job, "시험", 203, self.send)
        self.paper.clear()
        run_job(self.conn, job, "시험", 203, self.send, after=3)
        self.assertEqual(self.labels(), [4, 5])
        for bad in (-1, 6):
            with self.assertRaisesRegex(StoreError, "0~5"):
                run_job(self.conn, job, "시험", 203, self.send, after=bad)

    def test_stop_button(self):
        self.save(*[bill(n) for n in range(1, 9)])
        job, control = self.job(*range(1, 9)), Control()
        r = run_job(self.conn, job, "시험", 203, self.send, control, progress=lambda a, b: a >= 3 and control.stop())
        self.assertEqual((r.finished, self.labels()), (False, [1, 2, 3]))
        self.assertEqual(len(self.cur(store.unprinted)), 5)
        run_job(self.conn, job, "시험", 203, self.send, after=3)
        self.assertEqual(self.labels(), list(range(1, 9)))

    def test_waits_for_printer(self):
        """대기열이 줄어야 다음 묶음을 보낸다. 기다리는 중에도 중지가 듣는다."""
        self.save(*[bill(n) for n in range(1, 9)])
        job, control, left = self.job(*range(1, 9)), Control(), [0, 2, 2, 1, 5]
        seen = []

        def backlog():
            seen.append(len(self.labels()))
            if len(left) == 1:
                control.stop()
            return left.pop(0) if len(left) > 1 else left[0]
        control.backlog = backlog
        with mock.patch.object(control.stopped, "wait", lambda t: None):
            r = run_job(self.conn, job, "시험", 203, self.send, control)
        self.assertEqual((seen, self.labels(), r.finished), ([0, 3, 3, 3, 6], [1, 2, 3, 4, 5, 6], False))

    def test_db_lost_means_no_paper(self):
        self.save(*[bill(n) for n in range(1, 9)])
        conn, killer = self.connect(), self.conn
        job = self.job(*range(1, 9))

        def progress(done, total):
            if done == 3:                                      # 첫 묶음 뒤 서버가 끊김
                with killer, killer.cursor() as cur:
                    cur.execute("SELECT pg_terminate_backend(%s)", (conn.get_backend_pid(),))
        with self.assertRaisesRegex(StoreError, "DB 연결이 끊겨"):
            run_job(conn, job, "시험", 203, self.send, progress=progress)
        self.assertEqual(self.labels(), [1, 2, 3])              # 기록할 수 없으면 뽑지 않는다
        run_job(self.conn, job, "시험", 203, self.send, after=3)
        self.assertEqual(self.labels(), list(range(1, 9)))

    def after_first_batch(self, change):
        """첫 묶음(3건)을 보낸 뒤 change를 한 번 실행한다."""
        return lambda done, total: change() if done == 3 else None

    def test_cancelled_while_printing(self):
        self.save(*[bill(n) for n in range(1, 9)])
        job = self.job(*range(1, 9))

        def change():
            self.wms(5, hold=True)
            self.save(bill(60, orders=(f"{6:010d}",)))          # 6번 주문이 새 송장번호로 다시 들어옴
        r = run_job(self.conn, job, "시험", 203, self.send, progress=self.after_first_batch(change))
        self.assertEqual(self.labels(), [1, 2, 3, 4, 7, 8])
        self.assertEqual([(n, why) for n, why in r.skipped], [(no(5), "보류"), (no(6), "같은 주문이 새 송장번호로 다시 들어옴")])
        self.assertEqual(self.query("SELECT count(*) FROM ship_print_log WHERE tracking_no = ANY(%s)", [no(5), no(6)]), [(0,)])

    def test_changed_while_printing(self):                      # 라벨은 늘 DB에 남은 내용과 같아야 한다
        with mock.patch.object(ship_job, "render", lambda d, dpi, fmt: [("라벨", d.seq, d.items[0].location, 0)]):
            self.save(*[bill(n) for n in range(1, 9)])
            job = self.job(*range(1, 9))
            run_job(self.conn, job, "시험", 203, self.send, progress=self.after_first_batch(lambda: self.save(bill(5, loc="Z-9"))))
        self.assertEqual({p[1]: p[2] for p in self.paper if p[0] == "라벨"}[5], "Z-9")

    def test_login_ended_while_printing(self):
        self.save(*[bill(n) for n in range(1, 9)])
        job, calls = self.job(*range(1, 9)), []

        def check(conn):
            calls.append(1)
            if len(calls) == 2:
                raise StoreError("로그인이 끝났습니다")
        with self.assertRaisesRegex(StoreError, "로그인이 끝"):
            run_job(self.conn, job, "시험", 203, self.send, check=check)
        self.assertEqual(self.labels(), [1, 2, 3])

    def test_unconfirmed_only_when_allowed(self):
        self.save(bill(1), bill(2))
        self.wms(1)
        r = run_job(self.conn, self.job(1, 2), "시험", 203, self.send, allow=(store.READY,))
        self.assertEqual((self.labels(), [n for n, _ in r.skipped]), ([1], [no(2)]))

    def test_program_killed(self):
        """다른 프로세스에서 뽑다가 강제로 끈 뒤 이어 뽑는다."""
        self.save(*[bill(n) for n in range(1, 9)])
        job, out = self.job(*range(1, 9)), self.pg.dir / f"{self.db}.txt"
        code = textwrap.dedent("""
            import sys, time, psycopg2, ship_job
            port, db, job, out = sys.argv[1:]
            conn = psycopg2.connect(host="127.0.0.1", port=port, user="postgres", password=sys.stdin.readline().strip(), dbname=db)
            ship_job.BATCH = 3
            ship_job.render = lambda d, dpi, fmt: [d.seq]
            ship_job.render_separator = lambda *a: 0
            def send(pages, name):
                n = 0
                for p in pages:
                    n += 1
                    if p:
                        open(out, "a").write(f"{p}\\n")
                    if p == 5:
                        time.sleep(60)
                return n
            ship_job.run_job(conn, int(job), "시험", 203, send)
        """)
        p = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.pg.port), self.db, str(job), str(out)], stdin=subprocess.PIPE,
                             cwd=Path(ship_job.__file__).parent, text=True, encoding="utf-8")
        p.stdin.write(self.pg.password + "\n")
        p.stdin.flush()
        end = time.time() + 30
        while (not out.exists() or "5" not in out.read_text()) and p.poll() is None and time.time() < end:
            time.sleep(0.05)
        p.kill()
        p.wait()
        p.stdin.close()
        printed = [int(x) for x in out.read_text().split()]
        self.assertEqual(printed, [1, 2, 3, 4, 5])
        (j, sent, unsure), = self.cur(store.recent_jobs)
        self.assertEqual((j.status, sent, unsure), ("running", 3, 3))
        self.assertEqual({s.waybill.tracking_no for s in self.cur(store.unprinted)}, {no(7), no(8)})   # 4~6은 새 묶음으로 다시 나오지 않는다
        for _ in range(100):                                    # 서버가 끊긴 연결을 알아챌 때까지
            try:
                run_job(self.conn, job, "시험", 203, self.send, after=printed[-1])
                break
            except StoreError:
                time.sleep(0.05)
        self.assertEqual(printed + self.labels(), list(range(1, 9)))

    def test_blocked_on_resume(self):                          # 이어 뽑기 전에 취소된 송장은 빠진다
        self.save(*[bill(n) for n in range(1, 5)])
        job = self.job(*range(1, 5))
        run_job(self.conn, job, "시험", 203, self.send)
        self.paper.clear()
        self.wms(3, "배송전 전체 취소")
        r = run_job(self.conn, job, "시험", 203, self.send, after=1)
        self.assertEqual((self.labels(), r.skipped), ([2, 4], [(no(3), "전체 취소")]))

    def test_same_job_twice(self):
        self.save(bill(1))
        job, other = self.job(1), self.connect()
        store.lock_job(other, job)
        with self.assertRaisesRegex(StoreError, "다른 곳에서 뽑는 중"):
            run_job(self.conn, job, "시험", 203, self.send)
        self.assertEqual(self.paper, [])

    def test_print_many(self):
        self.save(*[bill(n) for n in range(1, 8)])
        run_job(self.conn, self.job(*range(1, 7)), "시험", 203, self.send)
        self.wms(2, "배송전 전체 취소")
        self.wms(3, status="배송")
        self.paper.clear()
        many = lambda reason, *ns, **kw: print_many(self.conn, [no(n) for n in ns], reason, "가짜", "90x60", "location", "PC", "시험", 203, self.send, **kw)[1]
        r = many("박스 변경", 1, 2, 3, 4, 5, 6, 7, 1, 99)
        self.assertEqual([(p[2], p[3]) for p in self.paper], [(no(n), 1) for n in (1, 4, 5, 6)])       # 같은 번호는 한 번만
        self.assertEqual({n for n, _ in r.skipped}, {no(2), no(3), no(7), no(99)})
        self.paper.clear()
        many("용지 걸림", 4, 1)
        many("송장 파손", 4)
        self.assertEqual([(p[2], p[3]) for p in self.paper], [(no(4), 1), (no(1), 1), (no(4), 2)])
        control = Control()
        r = many("송장 파손", 1, 4, 5, 6, control=control, progress=lambda a, b: a >= 3 and control.stop())
        self.assertEqual((r.finished, r.sent), (False, 3))
        with self.assertRaisesRegex(StoreError, "쓸 수 없는"):
            many("아무 말", 1)

    def test_print_one(self):
        self.save(bill(1))
        one = lambda reason=None, send=None: print_one(self.conn, no(1), reason, "가짜", "90x60", "location", "PC", "시험", 203, send or self.send)
        one()
        one("박스 변경")

        def broken(pages, name):
            raise PrintError("프린터 없음")
        with self.assertRaises(PrintError):
            one("용지 걸림", broken)
        one("송장 파손")
        self.assertEqual([p[3] for p in self.paper], [0, 1, 2])
        self.assertEqual([h.status for h in self.cur(store.history, no(1))], ["sent", "sent", "sending", "sent"])


class PartTest(StoreCase):
    def test_separators(self):
        a, b = datetime(2026, 12, 23, 9, 14), datetime(2026, 12, 23, 9, 41)
        bills = [bill(n) for n in range(1, 5)]
        for w, at in zip(bills, (a, b, a, b)):
            w.registered = at
        bills[1].batch = bills[3].batch = "싱글"
        self.save(*bills)
        for n in range(1, 5):
            self.wms(n)

        def titles(*order):
            self.run_sql("DELETE FROM ship_print_log; DELETE FROM ship_print_job")
            seen = []
            with mock.patch("ship_job.render_separator", lambda dong, brand, text, *a: seen.append(text)):
                run_job(self.conn, self.job(*order), "시험", 203, lambda pages, name: len(list(pages)))
            return seen
        self.assertEqual(titles(1, 3, 2, 4), ["12-23 09:14 · 2건", "12-23 09:41 싱글 · 2건"])      # 묶음별로 이어서
        self.assertEqual(titles(1, 2, 3, 4), ["4건"])                                             # 섞어서


if __name__ == "__main__":
    unittest.main()
