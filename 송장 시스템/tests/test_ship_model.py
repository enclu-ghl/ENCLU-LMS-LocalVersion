import unittest

from ship_model import LabelItem, fake_label, is_valid_tracking, item_mark, split_location

CASES = {
    "S": ("S",), "FA0605": ("FA0605",), "DI-15": ("DI", "15"), "TF-03-03": ("TF", "03", "03"),
    "AA-05-01-02": ("AA", "05", "01", "02"), " AA-05-01-02 ": ("AA", "05", "01", "02"),
    "A-1-2-3-4": ("A-1-2-3-4",), "A-": ("A-",), "A--1": ("A--1",),
    "": ("위치 없음",), "  ": ("위치 없음",), None: ("위치 없음",),
}


class ModelTest(unittest.TestCase):
    def test_split_location(self):
        for value, want in CASES.items():
            with self.subTest(value=value):
                self.assertEqual(split_location(value), want)

    def test_item_mark(self):
        cases = {
            ("◀샘플▶ 크림 5ml", False): ("샘플", "크림 5ml"), ("◀샘플▶크림", True): ("샘플", "크림"),
            ("[사은품] 크림", False): ("사은품", "크림"), (" [ 샘플 ][한정] 크림", False): ("샘플", "[한정] 크림"),
            ("[증정] 크림", False): ("사은품", "크림"), ("크림", True): ("사은품", "크림"), ("크림", False): ("", "크림"),
            ("[sample market] 크림 80ml", False): ("", "[sample market] 크림 80ml"),   # 실제 판매 상품
            ("샘플러 세트", False): ("", "샘플러 세트"), ("크림 [샘플]", False): ("", "크림 [샘플]"),
            ("[샘플]", False): ("샘플", ""),
        }
        for (name, gift), want in cases.items():
            with self.subTest(name=name, gift=gift):
                self.assertEqual(item_mark(LabelItem("S", name, 1, gift)), want)

    def test_tracking(self):
        self.assertTrue(is_valid_tracking("K0000000000001"))
        for bad in ("K000000000001", "k0000000000001", "K0000000000001\n", "", "0000000000001",
                    "K０000000000001"):
            with self.subTest(bad=bad):
                self.assertFalse(is_valid_tracking(bad))

    def test_fake_label(self):
        d = fake_label(31, seq=7, total=20)
        self.assertEqual((len(d.items), d.tracking_no, d.seq), (31, "K0000000000007", 7))


if __name__ == "__main__":
    unittest.main()