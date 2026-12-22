import unittest

from ship_model import fake_label, is_valid_tracking, split_location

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