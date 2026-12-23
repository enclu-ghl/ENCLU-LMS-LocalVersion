import os
import tempfile
import unittest
from pathlib import Path

from ship_check import channel_key, check, fill_locations, gift_summary, resolve_channels, to_label
from ship_files import FileError, load, split_pack, tidy
from ship_render import render
from tests import fake_files as F
from tests.fake_files import (KSE_HEADER, ORDER_HEADER, FAKE_PERSON, kse_row, order_row, save_html_xls,
                              save_xlsx)


class SplitPackTest(unittest.TestCase):
    def test_split(self):
        cases = {
            ("[DF-03] 크림 A(1), [DF-04] 토너(2)", 2): [("DF-03", "크림 A", 1), ("DF-04", "토너", 2)],
            ("[A-1] 크림(대용량), 2개입(3)", 1): [("A-1", "크림(대용량), 2개입", 3)],
            ("[A-1] 패치 60ea] [](1)", 1): [("A-1", "패치 60ea] []", 1)],
            ("[] 크림(1)", 1): [("", "크림", 1)],
            ("크림(1), 토너(2)", 2): [("", "크림", 1), ("", "토너", 2)],
            ("[사은품] 마스크팩(1)", 1): [("", "[사은품] 마스크팩", 1)],         # 로케이션이 아니라 표식
            ("[A-1] ◀샘플▶ 크림(1), [A-2] [한정] 토너(1)", 2): [("A-1", "◀샘플▶ 크림", 1), ("A-2", "[한정] 토너", 1)],
        }
        for (text, n), want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(split_pack(text, n), want)

    def test_unsure_is_rejected(self):       # 옵션코드 수와 다르거나 모양이 다르면 추측하지 않는다
        for text, n in (("[A-1] 크림(1)", 2), ("[A-1] 크림", 1), ("", 1), ("[A-1] 크림(0)", 1),
                        ("[A-1] 크림(1), [A-2] 토너(1)", 1), ("[A-1] 크림(1), 잘린 글", 1)):
            with self.subTest(text=text, n=n):
                self.assertIsNone(split_pack(text, n))


class TidyTest(unittest.TestCase):
    def test_tidy(self):
        cases = {
            ("A-1", "★3EA★풋 크림(노란색)]", 1): ("A-1", "풋 크림(노란색)", 3),     # 3개 묶음 1개 = 3개
            ("A-1", "★2 EA★ 크림[21호]", 2): ("A-1", "크림[21호]", 4),
            ("", "◀샘플▶  팩 ★1 EA★", 2): ("", "◀샘플▶ 팩", 2),
            ("", "◀샘플▶ [TF-03-03] 브러시", 1): ("TF-03-03", "◀샘플▶ 브러시", 1),   # 표식 뒤에 있는 로케이션
            ("", "[SPF50] 크림", 1): ("", "[SPF50] 크림", 1),
            ("A-1", "◀샘플▶ [B-2] 크림", 1): ("A-1", "◀샘플▶ [B-2] 크림", 1),
            ("A-1", "★2EA★ 가 ★3EA★", 1): ("A-1", "★2EA★ 가 ★3EA★", 1),           # 둘이면 손대지 않는다
            ("A-1", "★NEW★ 크림 3EA", 1): ("A-1", "★NEW★ 크림 3EA", 1),
        }
        for args, want in cases.items():
            with self.subTest(args=args):
                self.assertEqual(tidy(*args), want)


class FileCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def kse(self, *rows, name="k.xlsx", header=KSE_HEADER):
        return save_xlsx(self.dir / name, header, rows)

    def orders(self, *rows, name="o.xls"):
        return save_html_xls(self.dir / name, ORDER_HEADER, rows)


class LoadTest(FileCase):
    def test_group_by_tracking(self):
        got = load([self.kse(
            kse_row(1, order="0000000001", pack="[A-01] 크림(1), [A-02] 토너(1)", codes="C1,C2*3"),
            kse_row(2, order="0000000002"), kse_row(3, order="0000000001", kind="gift", pack="[G-1] ◀샘플▶ 팩(1)"),
            kse_row(4, "K0000000000002", "0000000003", "000000002"))])
        a, b = got.waybills
        self.assertEqual((a.tracking_no, a.orders, a.cart_nos, a.brands, a.region, len(a.items)),
                         ("K0000000000001", ("0000000001", "0000000002"), ("000000001",), ("샘플브랜드",), "E", 4))
        self.assertEqual([i.option_code for i in a.items[:2]], ["C1", "C2"])
        self.assertEqual([i.is_gift for i in a.items], [False, False, False, True])
        self.assertTrue(a.is_combined)          # 주문번호 2개 = 합포
        self.assertFalse(b.is_combined)

    def test_bundle_and_gift_is_single(self):   # 묶음 코드·사은품이 있어도 주문번호가 하나면 단품
        w, = load([self.kse(kse_row(1, pack="[A-1] 가(1), [A-2] 나(1)", codes="C1,C2"),
                            kse_row(2, kind="gift"))]).waybills
        self.assertFalse(w.is_combined)

    def test_same_rows_twice(self):             # 다시 받은 목록을 같이 넣어도 두 배가 되지 않는다
        r1, r2 = kse_row(1), kse_row(2, "K0000000000002", "0000000002", "000000002")
        got = load([self.kse(r1), self.kse(r1, r2, name="k2.xlsx")])
        self.assertEqual([len(w.items) for w in got.waybills], [1, 1])

    def test_kinds_and_numbers(self):
        k = self.kse(kse_row(1, cart=1, 접수번호="K0000000000001"))       # 숫자 칸도 글자로
        for path in (self.orders(order_row(order="0012")),
                     save_xlsx(self.dir / "o2.xlsx", ORDER_HEADER, [order_row(order="0012")])):
            got = load([k, path])
            self.assertEqual((got.orders[0].order_no, got.waybills[0].cart_nos), ("0012", ("1",)))

    def test_personal_data_dropped(self):
        got = load([self.kse(kse_row(1)), self.orders(order_row())])
        self.assertNotIn(FAKE_PERSON, repr(got))

    def test_bad_files(self):
        broken = self.dir / "b.xlsx"
        broken.write_bytes(b"PK\x03\x04broken")
        empty = self.dir / "e.xls"
        empty.write_bytes(b"")
        cases = {
            "열이 없습니다": self.kse(kse_row(1)[:-1], name="c1.xlsx", header=KSE_HEADER[:-1]),
            "모르는": save_xlsx(self.dir / "u.xlsx", ["가", "나"], [["1", "2"]]),
            "읽지 못했": str(broken), "비어": str(empty),
            "내용이 없": self.kse(name="n.xlsx"),
        }
        for word, path in cases.items():
            with self.subTest(word=word), self.assertRaises(FileError) as e:
                load([path])
            self.assertIn(word, str(e.exception))

    def test_orders_only(self):
        with self.assertRaises(FileError):
            load([self.orders(order_row())])


class CheckTest(FileCase):
    def reasons(self, *rows, orders=None, **kw):
        r = check(load([self.kse(*rows)] + ([self.orders(*orders)] if orders else [])), **kw)
        return r, {w.tracking_no: (list(b), list(c)) for w, b, c in r.rows}

    def test_clean(self):
        r, got = self.reasons(kse_row(1), orders=[order_row()])
        self.assertEqual(got["K0000000000001"], ([], []))
        self.assertEqual((r.missing_orders, r.orders_checked), ([], True))

    def test_blocked(self):
        cases = {
            "송장번호 형식": [kse_row(1, "X123")],
            "상품 줄": [kse_row(1, codes="C1,C2")],
            "판매처가 둘": [kse_row(1), kse_row(2, order="0000000002", alias="다른브랜드")],
            "장바구니가 둘": [kse_row(1), kse_row(2, order="0000000002", cart="000000009")],
        }
        for word, rows in cases.items():
            with self.subTest(word=word):
                (block, _), = self.reasons(*rows)[1].values()
                self.assertTrue(any(word in b for b in block), block)

    def test_one_bad_row_blocks_whole_waybill(self):     # 일부만 읽혀도 빠진 채로 뽑으면 안 된다
        (block, _), = self.reasons(kse_row(1), kse_row(2, order="0000000002", pack="깨진 글"))[1].values()
        self.assertEqual(len(block), 1)

    def test_warned(self):
        cases = {
            "판매처 없음": ([kse_row(1, alias="")], None), "로케이션 없음": ([kse_row(1, pack="[] 크림(1)")], None),
            "원본에 없는 주문": ([kse_row(1)], [order_row(order="0000000009")]),
            "장바구니번호가 원본과": ([kse_row(1)], [order_row(cart="000000009")]),
            "KSE 표시": ([kse_row(1, **{"통관이슈-확인필요": "확인"})], None),
        }
        for word, (rows, orders) in cases.items():
            with self.subTest(word=word):
                (block, warn), = self.reasons(*rows, orders=orders)[1].values()
                self.assertEqual(block, [])
                self.assertTrue(any(word in w for w in warn), warn)

    def test_dong(self):
        self.assertIn("동 미등록", " ".join(self.reasons(kse_row(1), dongs={"다른": "A동"})[1]["K0000000000001"][1]))
        r, got = self.reasons(kse_row(1), dongs={"샘플브랜드": "C동"})
        self.assertEqual(got["K0000000000001"][1], [])
        self.assertEqual(to_label(r.rows[0][0], date="2027-01-15", dongs={"샘플브랜드": "C동"}).dong, "C동")

    def test_missing_orders(self):               # 원본에 있는데 KSE에 없는 주문, 다른 택배사는 제외
        r, _ = self.reasons(kse_row(1), orders=[
            order_row(), order_row(order="0000000002"), order_row(order="0000000003", carrier="다른택배")])
        self.assertEqual([o.order_no for o in r.missing_orders], ["0000000002"])
        self.assertFalse(self.reasons(kse_row(1))[0].orders_checked)      # 원본을 안 넣으면 '검사 안 함'

    def test_missing_orders_other_market(self):   # 이지어드민 주문번호 = KSE 장바구니번호인 마켓
        r, got = self.reasons(kse_row(1, order="0000000001", cart="000000-20270115-0000000001"),
                              orders=[order_row(order="000000-20270115-0000000001", cart="")])
        self.assertEqual((r.missing_orders, got["K0000000000001"]), ([], ([], [])))

    def test_resolve_channels(self):
        dongs = {"샘플브랜드": "A동", "아마존-가": "B동", "라쿠텐-가": "B동", "라쿠텐-나": "D동"}
        rak = "000001-20270115-0000000001"
        got = load([self.kse(
            kse_row(1), kse_row(2, "K0000000000002", "2", "2", alias="", 마켓="Amazon"),
            kse_row(3, "K0000000000003", "3", rak, alias="라쿠텐", 마켓="rakuten"),
            kse_row(4, "K0000000000004", "4", rak.replace("000001-", "000002-", 1), alias="라쿠텐", 마켓="rakuten"))])
        ws = got.waybills
        unknown = resolve_channels(ws, dongs, {})
        self.assertEqual([w.brand for w in ws], ["샘플브랜드", "아마존-가", "라쿠텐", "라쿠텐"])   # 후보가 둘이면 추측하지 않는다
        self.assertEqual({k: len(v) for k, v in unknown.items()}, {channel_key(ws[2]): 1, channel_key(ws[3]): 1})
        self.assertEqual(resolve_channels(ws, dongs, {channel_key(ws[2]): "라쿠텐-나", channel_key(ws[3]): "없어진판매처"}).keys(),
                         {channel_key(ws[3])})
        self.assertEqual((ws[2].brand, to_label(ws[2], "2027-01-15", dongs=dongs).dong), ("라쿠텐-나", "D동"))

    def test_fill_locations(self):
        got = load([self.kse(
            kse_row(1, pack="[A-01] 가짜 크림(1), ◀샘플▶ 팩(2)", codes="C1,C2"),
            kse_row(2, "K0000000000002", "2", "2", pack="모르는 상품(1)", codes="C9"))])
        self.assertEqual(fill_locations(got.waybills, {"C1": "Z-99", "C2": "S"}), 1)
        self.assertEqual([[i.location for i in w.items] for w in got.waybills], [["A-01", "S"], [""]])   # KSE 위치가 우선
        self.assertEqual([w for _, _, w in check(got).rows], [(), ("로케이션 없음",)])                      # 못 찾으면 그대로 경고
        self.assertEqual(fill_locations(got.waybills, {"C2": "B-1"}), 0)

    def test_gift_summary(self):
        g = "◀샘플▶ 마스크팩"
        r, _ = self.reasons(
            kse_row(1), kse_row(2, kind="gift", pack=f"[G-1] {g}(2)"),
            kse_row(3, "K0000000000002", "0000000002", "000000002", pack=f"[A-1] 크림(1), [G-1] {g}(1)", codes="C1,G1"),
            kse_row(4, "K0000000000003", "0000000003", "000000003"))
        s, = gift_summary([w for w, _, _ in r.rows])
        self.assertEqual((s.brand, s.total, len(s.without)), ("샘플브랜드", 3, 1))
        self.assertEqual([(n, len(w)) for n, w in s.gifts], [("마스크팩", 2)])

    def test_label(self):
        r, _ = self.reasons(kse_row(1, pack="[B-2] 토너(1), [A-1] 크림(1)", codes="C2,C1"),
                            kse_row(2, order="0000000002", pack="[A-1] 크림(1)", codes="C1"))
        d = to_label(r.rows[0][0], date="2027-01-15", seq=7)
        self.assertEqual([(i.location, i.qty) for i in d.items], [("A-1", 2), ("B-2", 1)])
        self.assertEqual((d.order_no, d.order_count, d.cart_no, d.service, d.brand, d.market, d.seq),
                         ("0000000001", 2, "000000001", "KSE Light", "샘플브랜드", "샘플마켓", 7))
        self.assertEqual(len(render(d, 203)), 1)


class BatchTest(unittest.TestCase):
    def test_time_and_split_files(self):
        with tempfile.TemporaryDirectory() as d:
            header = [*F.KSE_HEADER, "배송접수일"]
            rows = [[*F.kse_row(n, f"K{n:013d}", f"{o:010d}", f"{o:09d}"), at] for n, o, at in
                    ((1, 1, "26-12-23 09:14"), (2, 2, "26-12-23 09:41"), (3, 3, "이상한 값"), (4, 4, ""))]
            rows.append([*F.kse_row(5, f"K{4:013d}", f"{5:010d}", f"{5:09d}"), "2026-12-23 09:50"])       # 4번 송장은 주문 두 개
            rows.append([*F.kse_row(6, f"K{6:013d}", f"{6:010d}", f"{1:09d}", alias="다른브랜드"), "26-12-23 09:47"])     # 장바구니번호만 1번과 같은 다른 판매처
            kse = F.save_xlsx(os.path.join(d, "k.xlsx"), header, rows)
            raw = F.save_xlsx(os.path.join(d, "원본.xlsx"), F.ORDER_HEADER, [F.order_row(f"{n:010d}", f"{n:09d}") for n in range(1, 6)])
            single = F.save_xlsx(os.path.join(d, "20261223_가_싱글.xlsx"), F.ORDER_HEADER, [F.order_row(f"{n:010d}", f"{n:09d}") for n in (1, 4)])
            bulk = F.save_xlsx(os.path.join(d, "20261223_가_일괄 (1).xlsx"), F.ORDER_HEADER, [F.order_row(f"{n:010d}", f"{n:09d}") for n in (2, 5)])
            got = load([kse]).waybills
            at = [w.registered and w.registered.strftime("%m-%d %H:%M") for w in got]
            self.assertEqual((at, {w.batch for w in got}), (["12-23 09:14", "12-23 09:41", None, "12-23 09:50", "12-23 09:47"], {""}))
            for files in ((kse, raw, single, bulk), (bulk, single, raw, kse)):
                r = load(files)
                self.assertEqual([w.batch for w in r.waybills], ["싱글", "일괄", "", "", ""])       # 두 파일에 걸친 송장은 비워 둔다
                self.assertEqual(len(r.orders), 5)


if __name__ == "__main__":
    unittest.main()
