import unittest
from importlib.util import find_spec

from ship_barcode import code128_values, draw_barcode, module_dots


class BarcodeTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(code128_values("K0000000000001"),
                         [104, 43, 16, 99, 0, 0, 0, 0, 0, 1, 73, 106])

    def test_dots(self):
        self.assertEqual((module_dots(203), module_dots(300)), (3, 4))

    def test_width(self):      # (134 + 여백 20) × 막대 폭
        self.assertEqual(draw_barcode("K0000000000001", 203, 100).width, 154 * 3)

    def test_rejects_bad(self):
        with self.assertRaises(ValueError):
            code128_values("K123")

    def test_too_thin(self):
        with self.assertRaises(ValueError):
            draw_barcode("K0000000000001", 203, 100, dots=1)

    @unittest.skipUnless(find_spec("pyzbar"), "pyzbar 없음 — 판독 시험 못 함")
    def test_decodes(self):
        from pyzbar.pyzbar import ZBarSymbol, decode
        for dpi in (203, 300):
            for i in range(200):
                no = f"K{i * 49999999999 % 10**13:013d}"
                img = draw_barcode(no, dpi, round(14 * dpi / 25.4)).convert("L")
                got = [r.data.decode() for r in decode(img, symbols=[ZBarSymbol.CODE128])]
                self.assertEqual(got, [no])


if __name__ == "__main__":
    unittest.main()