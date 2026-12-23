import threading
import unittest
from datetime import datetime

import ship_schema
import ship_store as store
from ship_files import Waybill
from ship_model import LabelItem
from ship_store import CHECK, READY, STOP, WAITING, StoreError
from tests.temp_pg import PgCase

DONGS = {"가": "A동", "나": "B동"}


def no(n):
    return f"K{n:013d}"


def bill(n, brand="가", orders=None, loc="A-1", items=None):
    return Waybill(no(n), "KSE Light", "E", "샘플마켓", (brand,), brand, orders or (f"{n:010d}",), (f"{n:09d}",),
                   items or [LabelItem(loc, "가짜 크림", 1, False, "C1")])


class StoreCase(PgCase):
    def setUp(self):
        super().setUp()
        ship_schema.create(self.conn)

    def save(self, *bills, **kw):
        return store.save(self.conn, list(bills), DONGS, "시험", **kw)

    def job(self, *numbers, conn=None):
        conn = conn or self.conn
        with conn, conn.cursor() as cur:
            return store.create_job(cur, [no(n) for n in numbers], "가짜", "90x60", "location", "PC", "시험")

    def cur(self, fn, *args):
        with self.conn, self.conn.cursor() as cur:
            return fn(cur, *args)

    def wms(self, n, cs="정상", hold=False, status="송장"):
        self.run_sql("INSERT INTO order_status_log (invoice_no, status, cs_status, is_hold) VALUES (%s, %s, %s, %s)", no(n), status, cs, hold)


class SchemaTest(PgCase):
    def test_create_drop(self):
        ship_schema.create(self.conn)
        self.assertEqual(set(self.query("SELECT tablename FROM pg_tables WHERE tablename LIKE 'ship%%'")), {(t,) for t in ship_schema.TABLES})
        with self.assertRaisesRegex(RuntimeError, "이미 있는 표"):
            ship_schema.create(self.conn)
        ship_schema.drop(self.conn)
        self.assertEqual(self.query("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"), [("order_status_log",)])   # 기존 표는 그대로

    def test_no_personal_columns(self):
        ship_schema.create(self.conn)
        cols = {c for (c,) in self.query("SELECT column_name FROM information_schema.columns WHERE table_name LIKE 'ship%%'")}
        self.assertFalse([c for c in cols if any(w in c for w in ("addr", "phone", "zip", "recipient", "receiver"))])

    def test_drop_refused_with_logs(self):
        ship_schema.create(self.conn)
        store.save(self.conn, [bill(1)], DONGS, "시험")
        store.claim_one(self.conn, no(1), None, "가짜", "90x60", "location", "PC", "시험")
        with self.assertRaisesRegex(RuntimeError, "출력 기록이 1건"):
            ship_schema.drop(self.conn)


class SaveTest(StoreCase):
    def test_save_and_read_back(self):
        items = [LabelItem("S", "◀샘플▶ 팩", 2, True, "C2"), LabelItem("A-1", "크림", 1, False, "C1")]
        got = self.save(bill(1, items=items, orders=("0001", "0002")), bill(2, "나"))
        self.assertEqual((got.new, got.same, got.updated), (2, 0, 0))
        s = self.cur(store.load_saved, [no(1)])[no(1)]
        self.assertEqual((s.waybill.items, s.waybill.orders, s.waybill.brand, s.dong, s.waybill.is_combined),
                         (items, ("0001", "0002"), "가", "A동", True))
        again = self.save(bill(1, items=items, orders=("0001", "0002")), bill(2, "나"))
        self.assertEqual((again.new, again.same, again.updated), (0, 2, 0))        # 같은 파일을 다시 넣어도 늘지 않는다

    def test_changed_content(self):
        self.save(bill(1), bill(2))
        self.job(2)
        store.claim_one(self.conn, no(2), None, "가짜", "90x60", "location", "PC", "시험")
        new = [bill(1, loc="B-9"), bill(2, loc="B-9")]
        got = self.save(*new)
        self.assertEqual((got.updated, got.conflicts), (1, [no(2)]))
        locs = lambda: [self.cur(store.load_saved, [no(n)])[no(n)].waybill.items[0].location for n in (1, 2)]
        self.assertEqual(locs(), ["B-9", "A-1"])                                   # 뽑은 송장은 그대로
        self.assertEqual(self.save(*new, overwrite=[no(2)]).updated, 1)
        self.assertEqual(locs(), ["B-9", "B-9"])
        self.assertEqual(self.query("SELECT count(*) FROM ship_event WHERE kind = '뽑은 송장 내용 변경'"), [(1,)])

    def test_superseded(self):
        self.save(bill(1, orders=("77",)))
        self.save(bill(2, orders=("77",)), bill(3, orders=("88",)), bill(4, orders=("88",)), bill(5, "나", orders=("77",)))
        rows = {s.waybill.tracking_no: s.superseded for s in self.cur(store.unprinted)}
        self.assertEqual(rows, {no(1): True, no(2): False, no(3): False, no(4): False, no(5): False})

    def test_sort(self):
        self.save(bill(1, "나"), bill(2, loc="A-10"), bill(3, loc="A-2"), bill(4, orders=("1", "2"), loc="A-1"))
        self.assertEqual([s.waybill.tracking_no for s in store.sort_for_print(self.cur(store.unprinted))], [no(3), no(2), no(4), no(1)])

    def test_batch_kept_and_filled(self):
        at = datetime(2026, 12, 23, 9, 14)
        self.run_sql("ALTER TABLE ship_waybill DROP COLUMN registered_at, DROP COLUMN batch")
        ship_schema.add_batch(self.conn)                         # 예전 표에 칸을 더한 경우
        ship_schema.add_batch(self.conn)
        self.save(bill(1), bill(2))

        def now():
            return self.query("SELECT tracking_no, registered_at, batch FROM ship_waybill ORDER BY 1")
        self.assertEqual(now(), [(no(1), None, ""), (no(2), None, "")])
        again = [bill(1), bill(2)]
        again[0].registered, again[1].batch = at, "일괄"
        self.assertEqual(self.save(*again).same, 2)
        self.assertEqual(now(), [(no(1), at, ""), (no(2), None, "일괄")])
        self.assertEqual(store.set_batch(self.conn, [no(1)], "싱글", "시험"), 1)
        self.assertEqual(self.save(bill(1), bill(2)).same, 2)      # 시간·이름이 없는 파일을 다시 넣어도 지워지지 않는다
        self.assertEqual(now(), [(no(1), at, "싱글"), (no(2), None, "일괄")])
        with self.assertRaises(StoreError):
            store.set_batch(self.conn, [no(1)], "모름", "시험")
        s = self.cur(store.load_saved, [no(1)])[no(1)]
        self.assertEqual((s.when, s.part), ("12-23 09:14", (s.dong, "가", at, "싱글")))

    def test_sort_ranks(self):
        def line(loc, qty, code, gift=False):
            return LabelItem(loc, code, qty, gift, code)
        self.save(bill(1, items=[line("A-1", 1, "가"), line("S", 5, "샘플", True)]), bill(2, items=[line("A-10", 3, "나")]),
                  bill(3, items=[line("A-9", 1, "나"), line("A-9", 1, "다")]),
                  bill(4, orders=("1", "2"), items=[line("A-5", 1, "가"), line("A-6", 1, "라")]), bill(5, "나", items=[line("A-0", 9, "가")]))
        rows = self.cur(store.unprinted)
        for order, want in ((["combined", "location"], [4, 1, 3, 2]), (["multi", "location"], [4, 3, 2, 1]), (["single", "multi", "location"], [3, 2, 1, 4]),
                            (["one"], [1, 4, 3, 2]), (["qty"], [2, 4, 3, 1]), (["product"], [1, 4, 2, 3]), ([], [1, 4, 3, 2])):
            self.assertEqual([s.waybill.tracking_no for s in store.sort_for_print(rows, order)], [no(n) for n in (*want, 5)], order)   # 판매처는 섞지 않는다
        for key in store.ORDERS:
            self.assertEqual(len(store.sort_for_print(rows, [key, "location"])), 5)
        with self.assertRaises(KeyError):
            store.sort_for_print(rows, ["모름"])


class StateTest(StoreCase):
    def test_judge(self):
        cases = [((["정상"], False, False), READY), (([], False, False), WAITING), ((["정상"], True, False), STOP),
                 ((["배송전 전체 취소"], False, False), STOP), ((["취소(WMS 미존재)"], False, False), STOP),
                 ((["정상", "배송전 전체 취소"], False, False), CHECK),            # 합포 중 한 주문만 취소
                 ((["배송전 부분 취소"], False, False), CHECK), ((["배송전 전체 교환"], False, False), CHECK),
                 ((["배송전 전체 교환"], True, False), STOP), ((["정상"], False, True), CHECK),
                 ((["처음 보는 값"], False, False), CHECK), ((["", "정상"], False, False), CHECK)]
        for args, want in cases:
            with self.subTest(args=args):
                self.assertEqual(store.judge(*args)[0], want)

    def test_from_db(self):
        self.save(*[bill(n) for n in range(1, 5)])
        self.wms(1)
        self.wms(2)
        self.wms(2, "배송전 부분 취소")
        self.wms(3, hold=True)
        got = self.cur(store.wms_states, [no(n) for n in range(1, 5)])
        self.assertEqual([got[no(n)][0] for n in range(1, 5)], [READY, CHECK, STOP, WAITING])
        self.assertEqual(self.cur(store.wms_states, []), {})


class ClaimTest(StoreCase):
    def test_two_pcs_at_once(self):
        numbers = list(range(1, 401))
        self.save(*[bill(n) for n in numbers])
        plans = [numbers, numbers[::-1]]                       # 서로 반대 순서로 잡아도 멈추지 않아야 한다
        conns = [self.connect(), self.connect()]
        jobs = [self.job(*p, conn=c) for p, c in zip(plans, conns)]
        got, errors, gate = [None, None], [], threading.Barrier(2)

        def work(k):
            try:
                gate.wait()
                mine = {}
                for start in range(0, 400, 40):
                    part = [(n + 1, no(plans[k][n])) for n in range(start, start + 40)]
                    mine.update(store.claim(conns[k], jobs[k], part, f"PC{k}"))
                got[k] = {t for _, t in mine.values()}
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=work, args=(k,)) for k in (0, 1)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(len(got[0] | got[1]), 400)
        self.assertEqual(got[0] & got[1], set())               # 같은 송장이 두 곳에서 나오지 않는다

    def test_excluded_and_other_job(self):
        self.save(bill(1), bill(2), bill(3))
        store.set_excluded(self.conn, no(1), True, "팀장", "", lambda cur: True)
        first = self.job(2)
        store.claim(self.conn, first, [(1, no(2))], "시험")
        job = self.job(1, 2, 3)
        got = store.claim(self.conn, job, [(1, no(1)), (2, no(2)), (3, no(3))], "시험", unconfirmed=[no(3)])
        self.assertEqual({k: v[1] for k, v in got.items()}, {3: no(3)})
        self.assertEqual(store.claim(self.conn, job, [(2, no(2))], "시험", resume=True), {})     # 남의 묶음 송장은 이어 뽑기로도 안 나온다
        self.assertEqual(self.query("SELECT unconfirmed FROM ship_print_log WHERE tracking_no = %s", no(3)), [(True,)])

    def test_job_lock(self):
        self.save(bill(1))
        job, other = self.job(1), self.connect()
        self.assertTrue(store.lock_job(self.conn, job))
        self.assertFalse(store.lock_job(other, job))
        self.conn.close()                                      # 프로그램이 꺼진 것과 같다
        self.assertTrue(any(store.lock_job(other, job) for _ in range(200)))


class ReprintTest(StoreCase):
    def one(self, reason=None):
        return store.claim_one(self.conn, no(1), reason, "가짜", "90x60", "location", "PC", "시험")[2]

    def test_count(self):
        self.save(bill(1))
        with self.assertRaisesRegex(StoreError, "아직 뽑지 않은"):
            self.one("박스 변경")
        self.assertEqual(self.one(), 0)
        with self.assertRaisesRegex(StoreError, "사유를 골라"):
            self.one()
        self.assertEqual([self.one(r) for r in ("용지 걸림", "박스 변경", "용지 걸림", "송장 파손")], [0, 1, 1, 2])
        self.run_sql("UPDATE ship_reprint_reason SET counted = false WHERE reason = '박스 변경'")
        self.assertEqual(self.one("시책 미적용"), 3)             # 설정을 바꿔도 지난 횟수는 그대로
        with self.assertRaisesRegex(StoreError, "쓸 수 없는"):
            self.one("아무 말")
        self.assertEqual([h.kind for h in self.cur(store.history, no(1))], ["first"] + ["reprint"] * 5)

    def test_exclude(self):
        self.save(bill(1))
        with self.assertRaisesRegex(StoreError, "마스터와 팀장"):
            store.set_excluded(self.conn, no(1), True, "팀원", "", lambda cur: False)
        store.set_excluded(self.conn, no(1), True, "팀장", "시험", lambda cur: True)
        self.assertEqual(self.cur(store.unprinted), [])
        with self.assertRaisesRegex(StoreError, "제외된 송장"):
            self.one()
        store.set_excluded(self.conn, no(1), False, "팀장", "", lambda cur: True)
        self.assertEqual(self.one(), 0)
        self.assertEqual([k for (k,) in self.query("SELECT kind FROM ship_event WHERE tracking_no IS NOT NULL ORDER BY id")], ["기록 제외", "제외 되돌리기"])


if __name__ == "__main__":
    unittest.main()
