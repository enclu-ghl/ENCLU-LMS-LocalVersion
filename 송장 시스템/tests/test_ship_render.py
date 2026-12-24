import unittest
from dataclasses import replace
from importlib.util import find_spec

from PIL import ImageChops, ImageOps

from ship_model import LabelData, LabelItem, fake_label
from ship_render import (FORMATS, compose, fit_cart, render_separator, fit_name, footer_texts, header_room, header_texts,
                         name_font, paginate, render, small_font)

HAS_ZBAR = find_spec("pyzbar") is not None
need_zbar = unittest.skipUnless(HAS_ZBAR, "pyzbar 없음 — 판독 시험 못 함")


def scan(img):
    from pyzbar.pyzbar import ZBarSymbol, decode
    return [r.data.decode() for r in decode(img.convert("L"), symbols=[ZBarSymbol.CODE128])]


class RenderTest(unittest.TestCase):
    def test_size(self):
        self.assertEqual([render(fake_label(3), d)[0].size for d in (203, 300)],
                         [(719, 480), (1063, 709)])

    def test_no_item_lost(self):
        for dpi in (203, 300):
            for long in (False, True):
                for n in range(1, 32):
                    d = fake_label(n, long_names=long)
                    pages = paginate(d, dpi)
                    with self.subTest(dpi=dpi, long=long, n=n):
                        self.assertEqual([r[0] for p in pages for r in p.rows], list(d.items))
                        self.assertTrue(all(p.rows for p in pages))
                        self.assertEqual([(p.index, p.count) for p in pages],
                                         [(i + 1, len(pages)) for i in range(len(pages))])

    @need_zbar
    def test_all_formats(self):
        for key, fmt in FORMATS.items():
            for dpi in (203, 300):
                for n in (1, 8, 31):
                    d = fake_label(n, long_names=True)
                    with self.subTest(key=key, dpi=dpi, n=n):
                        self.assertEqual([r[0] for p in paginate(d, dpi, fmt) for r in p.rows],
                                         list(d.items))
                        for img in render(d, dpi, fmt):
                            self.assertEqual(scan(img), [d.tracking_no])

    @need_zbar
    def test_compose_a4(self):
        fmt = FORMATS["a4-8"]
        cells = [render(fake_label(1, seq=i), 300, fmt)[0] for i in range(1, 11)]
        sheets = list(compose(cells, 300, fmt))
        self.assertEqual([s.size for s in sheets], [(2480, 3508)] * 2)
        self.assertEqual([len(scan(s)) for s in sheets], [8, 2])
        self.assertEqual(sorted(scan(sheets[0]) + scan(sheets[1])),
                         [f"K{i:013d}" for i in range(1, 11)])

    def test_compose_order(self):      # 왼쪽 위부터 오른쪽, 다음 줄
        fmt = FORMATS["a4-8"]
        cell = render(fake_label(1), 300, fmt)[0]
        sheet = next(compose([cell], 300, fmt))
        x0, y0, x1, y1 = ImageOps.invert(sheet.convert("L")).getbbox()
        self.assertTrue(x1 <= sheet.width // 2 and y1 <= round(80 * 300 / 25.4))

    def test_formats_fill_paper(self):
        for f in FORMATS.values():
            self.assertAlmostEqual(sum(f.row_mm), f.paper_mm[1])
            self.assertLessEqual(f.cell_mm[1], min(f.row_mm))

    def test_a4_uneven_rows(self):
        fmt = FORMATS["a4-8"]
        cells = [render(fake_label(31, seq=i), 300, fmt)[0] for i in range(1, 9)]
        sheet = ImageOps.invert(next(compose(cells, 300, fmt)).convert("L"))

        def px(mm):
            return round(mm * 300 / 25.4)
        for cut in (80, 148.5, 217):
            self.assertIsNone(
                sheet.crop((0, px(cut - 4) + 1, sheet.width, px(cut + 4) - 1)).getbbox())

    def test_margin_blank(self):       # 모든 용지: 정한 여백 안쪽만 인쇄
        for key, fmt in FORMATS.items():
            for dpi in (203, 300):
                m = round(fmt.margin_mm * dpi / 25.4)
                for img in render(fake_label(31, long_names=True, reprint_count=2), dpi, fmt):
                    x0, y0, x1, y1 = ImageOps.invert(img.convert("L")).getbbox()
                    with self.subTest(key=key, dpi=dpi):
                        self.assertTrue(x0 >= m and y0 >= m
                                        and x1 <= img.width - m and y1 <= img.height - m)

    def test_five_short_items_fit_one_page(self):
        self.assertEqual(len(paginate(fake_label(5), 203)), 1)

    def test_long_name_printed_whole(self):       # 실측 최대 55자: 모든 용지에서 한 글자도 안 빠진다
        name = "띄어쓰기없는긴이름" * 5 + "가나다라 100ml"
        self.assertEqual(len(name), 55)
        for key, fmt in FORMATS.items():
            for dpi in (203, 300):
                d = replace(fake_label(1), items=(LabelItem("S", name, 1, True),))
                with self.subTest(key=key, dpi=dpi):
                    lines = paginate(d, dpi, fmt)[0].rows[0][1]
                    self.assertEqual("".join(lines).replace(" ", ""), name.replace(" ", ""))

    def test_very_long_name_keeps_both_ends(self):
        font = name_font(203)
        lines = fit_name("시작이름" + "가" * 300 + " 옵션 #02 100ml", font, 300)
        self.assertEqual(len(lines), 6)
        self.assertTrue(lines[0].startswith("시작이름"))
        self.assertTrue(lines[-1].endswith("옵션 #02 100ml"))
        self.assertEqual("".join(lines).count("…"), 1)
        self.assertTrue(all(font.getlength(s) <= 300 for s in lines))

    def test_number_and_unit_not_split(self):     # 100ml가 1 / 00ml로 나뉘면 잘못 읽는다
        font = name_font(203)
        for n in range(1, 40):
            with self.subTest(n=n):
                self.assertTrue(any("100ml" in s for s in fit_name("가" * n + "100ml", font, 300)))
        lines = fit_name("A" * 100, font, 300)    # 한 줄보다 긴 영문은 나눌 수밖에 없다
        self.assertEqual("".join(lines), "A" * 100)

    def test_short_bracket_stays_together(self):  # '(100매' 다음 줄에 ')'만 남지 않는다 (2026-12-24 실제 파일)
        font = name_font(203)
        for tail in ("(100매)", "[100매]", "(아주 긴 괄호 속 설명 글 100ml)", "(100매) 기획"):
            for n in range(1, 40):
                text = "가" * n + " " + tail
                with self.subTest(tail=tail, n=n):
                    lines = fit_name(text, font, 300)
                    self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", ""))
                    self.assertFalse(any(s[0] in ")]" for s in lines))
                    self.assertTrue(len(tail) > 12 or any(tail[:6] in s for s in lines))
                    self.assertTrue("ml" not in tail or any("100ml)" in s for s in lines))

    def test_name_edge_values(self):   # 줄바꿈·빈 이름이 와도 멈추지 않는다
        font = name_font(203)
        self.assertEqual(fit_name("샘플\n크림", font, 300), ("샘플 크림",))
        self.assertEqual(fit_name("  ", font, 300), ("상품명 없음",))

    def test_huge_values_do_not_crash(self):   # 긴 로케이션·큰 수량·긴 브랜드
        base = fake_label(1)
        d = LabelData(base.tracking_no, "KSE Light" * 3, "E", "1" * 40, "브랜드" * 10, "마켓" * 10,
                      (LabelItem("A-1-2-3-4-5-6-7-8-9-10", "이름", 123456),
                       LabelItem("ABCDEFGH-123456789-1-2", "이름", 1)),
                      base.date, 12345, 30000, 12)
        for fmt in FORMATS.values():
            img = render(d, 203, fmt)[0]
            m = round(fmt.margin_mm * 203 / 25.4)
            x0, y0, x1, y1 = ImageOps.invert(img.convert("L")).getbbox()
            self.assertTrue(x0 >= m and x1 <= img.width - m)

    @need_zbar
    def test_every_page_scans(self):
        d = fake_label(31)
        for dpi in (203, 300):
            for dots in (None, 2):
                for img in render(d, dpi, dots=dots):
                    self.assertEqual(scan(img), [d.tracking_no])

    def test_empty_items_rejected(self):
        with self.assertRaises(ValueError):
            render(fake_label(0), 203)

    def test_header_texts(self):
        self.assertFalse(any("재출력" in s for s in header_texts(fake_label(1))))
        self.assertIn("재출력 2회", header_texts(fake_label(1, reprint_count=2)))

    def test_header_order_and_cart(self):
        d = replace(fake_label(1), order_no="0000000001", cart_no="000000009")
        self.assertEqual(header_texts(d)[1:3], ["주문 0000000001", "장바구니 000000009"])
        self.assertEqual(header_texts(replace(d, order_count=3))[1], "주문 0000000001 외 2건")
        self.assertFalse(any("장바구니" in s for s in header_texts(replace(d, cart_no=""))))

    def test_quantity_two_or_more_is_inverted(self):     # 수량 2개 이상만 검은 바탕
        def black(qty):
            d = replace(fake_label(1), items=(LabelItem("S", "이름", qty),))
            img = render(d, 203)[0].convert("L")
            cell = img.crop((640, 176, 700, 210))
            return cell.histogram()[0] / (cell.width * cell.height)
        self.assertLess(black(1), 0.3)
        for qty in (2, 12, 123456):
            with self.subTest(qty=qty):
                self.assertGreater(black(qty), 0.5)

    def test_sample_mark(self):                           # 표식은 상자로, 이름에서는 표시 글자를 뺀다
        d = replace(fake_label(1), items=(LabelItem("S", "◀샘플▶ 크림 5ml", 1),))
        self.assertEqual(paginate(d, 203)[0].rows[0][1], ("크림 5ml",))
        plain = replace(d, items=(LabelItem("S", "크림 5ml", 1),))
        for key, fmt in FORMATS.items():
            with self.subTest(key=key):
                a, b = (render(x, 203, fmt)[0].convert("L") for x in (d, plain))
                self.assertIsNotNone(ImageChops.difference(a, b).getbbox())
        only = replace(d, items=(LabelItem("S", "[샘플]", 1),))
        self.assertEqual(paginate(only, 203)[0].rows[0][1], ("상품명 없음",))

    def test_dong_printed(self):                          # 동 유무에 따라 머리글만 달라진다
        d = fake_label(1)
        with_dong, without = (render(x, 203)[0].convert("L") for x in (d, replace(d, dong="")))
        x0, y0, x1, y1 = ImageChops.difference(with_dong, without).getbbox()
        self.assertTrue(x0 > 400 and y1 < 60)

    def test_header_numbers_not_cut(self):    # 가장 긴 아마존 형식도 …로 잘리지 않는다
        no = "000-0000000-0000000"
        d = replace(fake_label(1), order_no=no, cart_no=no, order_count=12)
        for key, fmt in FORMATS.items():
            for dpi in (203, 300):
                font, room = small_font(dpi, fmt.scale, shrink=True), header_room(d, dpi, fmt)
                for text in header_texts(d)[1:3]:
                    with self.subTest(key=key, dpi=dpi, text=text):
                        self.assertLessEqual(font.getlength(text), room)

    def test_separator(self):
        for fmt in (FORMATS[k] for k in ("90x60", "100x80", "100x150")):
            img = render_separator("A동", "아주 긴 판매처 이름을 가진 샘플 브랜드 이름", "1,234건", 203, fmt)
            self.assertEqual(img.size, render(fake_label(1), 203, fmt)[0].size)
            self.assertEqual(img.getpixel((0, 0)), 255 if img.getpixel((0, 0)) > 1 else 1)          # 가장자리는 흰색

    def test_single_print_has_no_number(self):
        d = replace(fake_label(1), seq=0)
        self.assertEqual(footer_texts(d, paginate(d, 203)[0])[2], d.date)

    def test_long_cart_no_keeps_readable_size(self):   # 26자 장바구니번호는 앞말을 빼고 크게 찍는다
        no = "000000-00000000-0000000000"
        d = replace(fake_label(1), cart_no=no)
        for dpi in (203, 300):
            room = header_room(d, dpi, FORMATS["90x60"])
            self.assertEqual(fit_cart(f"장바구니 {no}", small_font(dpi), room), no)
            self.assertEqual(fit_cart("장바구니 000000001", small_font(dpi), room), "장바구니 000000001")
            self.assertLessEqual(small_font(dpi).getlength(no) * 0.7, room)

    def test_seven_short_rows_kept(self):     # 머리글에 줄을 더해도 90×60에 7줄이 들어간다
        for dpi in (203, 300):
            self.assertEqual(len(paginate(fake_label(7, reprint_count=2), dpi)), 1)

    def test_footer_texts(self):
        base = fake_label(5, seq=123, total=310, long_names=True)
        items = tuple(LabelItem(i.location, i.name, q) for i, q in zip(base.items, (1, 1, 1, 2, 3)))
        d = LabelData(base.tracking_no, base.service, base.region, base.order_no, base.brand,
                      base.market, items, "2027-01-15", 123, 310)
        p = paginate(d, 203)[0]
        right = "2027-01-15 · 출력 No.123"
        self.assertEqual(footer_texts(d, replace(p, index=1, count=2)),
                         ("5종·총 8개", "1/2장 · 다음 장 있음", right))
        self.assertEqual(footer_texts(d, replace(p, index=2, count=2))[1], "2/2장")
        self.assertEqual(footer_texts(d, replace(p, index=1, count=1)),     # 한 장짜리는 장수를 안 찍는다
                         ("5종·총 8개", "", right))

    def test_barcode_must_leave_header_room(self):   # 막대가 넓어 머리글이 뭉개지면 거부
        with self.assertRaises(ValueError):
            render(fake_label(1), 203, dots=4)
        for fmt in FORMATS.values():
            for dpi in (203, 300):
                for dots in (None, 2, 3):
                    render(fake_label(1), dpi, fmt, dots)


if __name__ == "__main__":
    unittest.main()