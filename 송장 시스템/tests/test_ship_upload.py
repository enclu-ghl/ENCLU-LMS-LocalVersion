import unittest

from openpyxl import load_workbook

from ship_files import FileError
from ship_upload import HEADER, make_upload
from tests.fake_files import FAKE_PERSON, save_xlsx
from tests.test_ship_files import FileCase


def row(n, tracking="K0000000000001", mgmt="0000001", market="샘플마켓"):
    r = dict.fromkeys(HEADER, None)
    r.update({"번호": n, "등록일": "20270115", "접수번호": tracking, "판매마켓": market, "주문번호": "0012",
              "판매자코드": mgmt, "받는사람": FAKE_PERSON, "받는사람전화": "0900000000", "금액": "10.00"})
    return [r[h] for h in HEADER]


class UploadTest(FileCase):
    def src(self, *rows, header=HEADER, name="list.xlsx"):
        return save_xlsx(self.dir / name, header, rows)

    def test_only_header_removed(self):
        rows = [row(1), row(2, market="gift", mgmt="EVENT_1"), row(3, "K0000000000002", "0000002")]
        got = make_upload(self.src(*rows))
        out = [[c.value for c in r] for r in load_workbook(got.path).worksheets[0].iter_rows(max_col=26)]
        self.assertEqual(out, rows)                          # 앞자리 0·자료형·빈칸까지 그대로
        self.assertEqual((got.rows, got.trackings, got.warnings), (3, {"K0000000000001", "K0000000000002"}, []))
        self.assertEqual((out[0][2], out[0][11]), ("K0000000000001", "0000001"))     # C열 송장번호, L열 관리번호

    def test_never_overwrites(self):
        src = self.src(row(1))
        self.assertEqual(len({make_upload(src).path for _ in range(3)}), 3)
        self.assertEqual(len(list(load_workbook(src).worksheets[0].iter_rows())), 2)   # 원본은 그대로

    def test_rejected(self):
        moved = [HEADER[1], HEADER[0], *HEADER[2:]]
        cases = {
            "열 순서": self.src(row(1), header=moved, name="a.xlsx"),
            "내용이 없": self.src(name="b.xlsx"),
            "송장번호 형식": self.src(row(1, "X1"), name="c.xlsx"),
            "송장번호가 둘": self.src(row(1), row(2, "K0000000000002"), name="d.xlsx"),       # 뒤의 송장이 앞을 덮어쓴다
        }
        for word, path in cases.items():
            before = len(list(self.dir.iterdir()))
            with self.subTest(word=word), self.assertRaises(FileError) as e:
                make_upload(path)
            self.assertIn(word, str(e.exception))
            self.assertNotIn(FAKE_PERSON, str(e.exception))
            self.assertEqual(len(list(self.dir.iterdir())), before)        # 실패하면 파일을 남기지 않는다

    def test_warnings(self):
        got = make_upload(self.src(row(1, mgmt=None)))
        self.assertIn("관리번호", got.warnings[0])


if __name__ == "__main__":
    unittest.main()
