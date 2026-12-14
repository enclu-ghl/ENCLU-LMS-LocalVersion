"""단순 텍스트 정리 (AX-20261214-01) — 읽기·변환·.xls 저장·재검증.

실행: 주문파일정리 프로그램 폴더에서  py -B -m unittest tests.test_text_tidy -v
DB·화면을 쓰지 않는다(GUI 연결 부분은 FsgPlatform만 모듈 상수 확인).
"""
import datetime as dt
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = ""
import text_tidy as tt  # noqa: E402

import openpyxl  # noqa: E402
import xlrd  # noqa: E402
import xlwt  # noqa: E402


def read_xls(path):
    bk = xlrd.open_workbook(path)
    out = []
    for sh in bk.sheets():
        rows = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                row.append((cell.ctype, cell.value))
            rows.append(row)
        out.append((sh.name, rows))
    return out


class ValueRules(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(tt.number_text(20261214.0), "20261214")
        self.assertEqual(tt.number_text(1196363257.0), "1196363257")
        self.assertEqual(tt.number_text(3990.0), "3990")
        self.assertEqual(tt.number_text(0.1), "0.1")
        self.assertEqual(tt.number_text(-12.5), "-12.5")
        self.assertEqual(tt.number_text(1e20), "100000000000000000000")   # 지수 표기 금지
        self.assertEqual(tt.number_text(1.5e-7), "0.00000015")
        self.assertEqual(tt.number_text(7), "7")
        self.assertEqual(tt.number_text(True), "TRUE")

    def test_dates(self):
        self.assertEqual(tt.datetime_text(dt.datetime(2026, 12, 8, 11, 57, 14, 400000)), "2026-12-08 11:57:14")
        self.assertEqual(tt.datetime_text(dt.datetime(2026, 12, 31, 23, 59, 59, 600000)), "2027-01-01 00:00:00")  # 반올림으로 날짜 넘어감
        self.assertEqual(tt.datetime_text(dt.datetime(2026, 12, 8), with_time=False), "2026-12-08")
        self.assertEqual(tt.time_text(dt.time(9, 5, 3)), "09:05:03")

    def test_format_has_time(self):
        self.assertTrue(tt._format_has_time("m/d/yy h:mm"))
        self.assertTrue(tt._format_has_time("yyyy-mm-dd hh:mm:ss"))
        self.assertFalse(tt._format_has_time("yyyy-mm-dd"))
        self.assertFalse(tt._format_has_time('yyyy"h"mm'))           # 따옴표 안 글자는 무시

    def test_trim_keeps_middle_blanks(self):
        rows = [["a", "", "b", ""], ["", "", "", ""], ["c", "", "", ""], ["", "", "", ""]]
        self.assertEqual(tt._trim(rows), [["a", "", "b"], ["", "", ""], ["c", "", ""]])

    def test_output_filename(self):
        when = dt.datetime(2026, 12, 14, 10, 0)
        self.assertEqual(tt.output_filename("홀리카", when), "261214_홀리카_수동파일.xls")
        self.assertEqual(tt.output_filename("A/B:C", when), "261214_A_B_C_수동파일.xls")


class ReadAndSave(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def p(self, name):
        return os.path.join(self.d, name)

    def _make_xls(self):
        """WMS/수동 주문 파일과 같은 구성의 진짜 BIFF .xls (숫자·날짜·글자·불리언·빈칸, 시트 2개)."""
        wb = xlwt.Workbook(encoding="utf-8")
        s1 = wb.add_sheet("주문")
        date_fmt = xlwt.easyxf(num_format_str="m/d/yy h:mm")
        day_fmt = xlwt.easyxf(num_format_str="yyyy-mm-dd")
        money = xlwt.easyxf(num_format_str="#,##0")
        for c, h in enumerate(["발송일", "주문일", "입금일", "상품코드", "우편번호", "금액", "비율", "확인", "비고"]):
            s1.write(0, c, h)
        s1.write(1, 0, 20261214)
        s1.write(1, 1, dt.datetime(2026, 12, 8, 11, 57, 14), date_fmt)
        s1.write(1, 2, dt.datetime(2026, 12, 9), day_fmt)
        s1.write(1, 3, 1196363257)
        s1.write(1, 4, "'160-0023")
        s1.write(1, 5, 3990, money)
        s1.write(1, 6, 0.15)
        s1.write(1, 7, True)
        s1.write(1, 8, "  앞뒤 공백  ")
        s1.write(3, 0, "중간 빈 행 다음")           # 2행(0부터) 통째로 빈 행
        s2 = wb.add_sheet("메모")
        s2.write(0, 0, "0012")
        path = self.p("in.xls")
        wb.save(path)
        return path

    def test_real_xls_roundtrip(self):
        src = self._make_xls()
        sheets, warnings = tt.read_as_text(src)
        self.assertEqual(warnings, [])
        self.assertEqual([n for n, _ in sheets], ["주문", "메모"])
        rows = sheets[0][1]
        self.assertEqual(rows[1], ["20261214", "2026-12-08 11:57:14", "2026-12-09", "1196363257",
                                   "'160-0023", "3990", "0.15", "TRUE", "  앞뒤 공백  "])
        self.assertEqual(rows[2], [""] * 9)                       # 중간 빈 행 유지
        self.assertEqual(rows[3][0], "중간 빈 행 다음")
        self.assertEqual(sheets[1][1], [["0012"]])

        out = self.p("out.xls")
        info = tt.save_xls_verified(sheets, out)
        self.assertEqual(info["sheets"], 2)
        back = read_xls(out)
        self.assertEqual([n for n, _ in back], ["주문", "메모"])
        for _, brows in back:
            for row in brows:
                for ctype, val in row:
                    self.assertIn(ctype, (xlrd.XL_CELL_TEXT, xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK), val)
        self.assertEqual(back[0][1][1][1], (xlrd.XL_CELL_TEXT, "2026-12-08 11:57:14"))
        self.assertEqual(back[0][1][1][4], (xlrd.XL_CELL_TEXT, "'160-0023"))
        # 텍스트 서식(@) 확인
        bk = xlrd.open_workbook(out, formatting_info=True)
        xf = bk.xf_list[bk.sheet_by_index(0).cell_xf_index(1, 0)]
        self.assertEqual(bk.format_map[xf.format_key].format_str, "@")
        self.assertFalse([f for f in os.listdir(self.d) if f.startswith(".~tidy_")])   # 임시 파일 정리

    def test_xlsx(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Sheet A"
        ws.append(["주문일", "날짜만", "코드", "금액", "불리언", "수식", "빈칸", "끝"])
        ws.append([dt.datetime(2026, 12, 8, 11, 57, 14), dt.datetime(2026, 12, 9), 1196363257, 3990.0, False,
                   "=1+1", None, "x"])
        ws["A2"].number_format = "yyyy-mm-dd hh:mm:ss"
        ws["B2"].number_format = "yyyy-mm-dd"
        ws2 = wb.create_sheet("두번째")
        ws2["B2"] = "'0012"
        src = self.p("in.xlsx")
        wb.save(src)
        sheets, warnings = tt.read_as_text(src)
        self.assertEqual([n for n, _ in sheets], ["Sheet A", "두번째"])
        self.assertEqual(sheets[0][1][1], ["2026-12-08 11:57:14", "2026-12-09", "1196363257", "3990", "FALSE",
                                           "=1+1", "", "x"])
        self.assertEqual(len(warnings), 1)                           # openpyxl 저장 파일은 수식 계산 결과가 없음
        self.assertEqual(sheets[1][1], [["", ""], ["", "'0012"]])
        tt.save_xls_verified(sheets, self.p("out.xls"))

    def test_html_fake_xls(self):
        src = self.p("wms.xls")
        with open(src, "w", encoding="utf-8") as f:
            f.write("<html><body><table><tr><th>주문번호</th><th>수량</th></tr>"
                    "<tr><td> TT-001 </td><td>0012</td></tr><tr><td>TT-002</td><td></td></tr></table>"
                    "<table><tr><td>두번째 표</td></tr></table></body></html>")
        sheets, warnings = tt.read_as_text(src)
        self.assertEqual(sheets[0][0], "wms")
        self.assertEqual(sheets[0][1], [["주문번호", "수량"], ["TT-001", "0012"], ["TT-002", ""]])
        self.assertEqual(len(warnings), 1)
        tt.save_xls_verified(sheets, self.p("out.xls"))

    def test_csv_cp932_and_na_kept(self):
        src = self.p("in.csv")
        with open(src, "wb") as f:
            f.write("名前,値,空\n山田　太郎,NA,\n,0012,\n".encode("cp932"))
        sheets, _ = tt.read_as_text(src)
        self.assertEqual(sheets[0][1], [["名前", "値", "空"], ["山田　太郎", "NA", ""], ["", "0012", ""]])
        tt.save_xls_verified(sheets, self.p("out.xls"))
        self.assertEqual(read_xls(self.p("out.xls"))[0][1][1][1], (xlrd.XL_CELL_TEXT, "NA"))

    def test_csv_cp949_korean_not_garbled(self):
        """Codex 검토 지적 1: cp949 한글이 cp932로 오판되면 반각 가타카나로 깨진다."""
        for text in ("가나다\n", "주문번호,수량\nTT-001,2\n", "브랜드,메모\n홀리카,서울시 강남구\n"):
            src = self.p("ko.csv")
            with open(src, "wb") as f:
                f.write(text.encode("cp949"))
            sheets, _ = tt.read_as_text(src)
            self.assertEqual(sheets[0][1], [r.split(",") for r in text.strip().split("\n")])

    def test_csv_japanese_still_cp932(self):
        for text in ("名前,住所\n山田　太郎,東京都新宿区\n", "ｶﾀｶﾅ,テスト\n"):
            raw = text.encode("cp932")
            self.assertEqual(tt.decode_csv_bytes(raw), text)

    def test_html_spaces(self):
        """Codex 검토 지적 2(부분 수용): 소스 줄바꿈·들여쓰기는 제거, &nbsp;·전각 공백은 보존, &nbsp;만 있으면 빈칸."""
        src = self.p("sp.xls")
        with open(src, "w", encoding="utf-8") as f:
            f.write("<table><tr>\n  <td>\n    A\n  </td><td>&nbsp;B&nbsp;</td><td>　C</td><td>&nbsp;</td><td>x</td></tr></table>")
        sheets, _ = tt.read_as_text(src)
        self.assertEqual(sheets[0][1], [["A", "\xa0B\xa0", "　C", "", "x"]])

    def test_unsupported_ext(self):
        src = self.p("a.txt")
        open(src, "w").close()
        with self.assertRaises(tt.TextTidyError):
            tt.read_as_text(src)


class Limits(unittest.TestCase):
    def test_boundaries(self):
        ok = [("s", [["x"] * tt.XLS_MAX_COLS])]
        self.assertEqual(tt.check_xls_limits(ok), [])
        self.assertTrue(tt.check_xls_limits([("s", [["x"] * (tt.XLS_MAX_COLS + 1)])]))
        self.assertEqual(tt.check_xls_limits([("s", [["a" * tt.XLS_MAX_CELL_CHARS]])]), [])
        self.assertTrue(tt.check_xls_limits([("s", [["a" * (tt.XLS_MAX_CELL_CHARS + 1)]])]))
        self.assertEqual(tt.check_xls_limits([("s", [[""]] * tt.XLS_MAX_ROWS)]), [])
        self.assertTrue(tt.check_xls_limits([("s", [[""]] * (tt.XLS_MAX_ROWS + 1))]))
        self.assertTrue(tt.check_xls_limits([("가" * 32, [["x"]])]))


class SafeReplace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "261214_테스트_수동파일.xls")
        with open(self.out, "wb") as f:
            f.write(b"OLD")

    def tearDown(self):
        self.tmp.cleanup()

    def test_overwrite_ok(self):
        tt.save_xls_verified([("s", [["새 값"]])], self.out)
        self.assertEqual(read_xls(self.out)[0][1][0][0], (xlrd.XL_CELL_TEXT, "새 값"))

    def test_locked_target_keeps_old(self):
        with mock.patch.object(tt.os, "replace", side_effect=PermissionError("locked")):
            with self.assertRaises(tt.TextTidyError) as cm:
                tt.save_xls_verified([("s", [["새 값"]])], self.out)
        self.assertIn("열려 있어", str(cm.exception))
        with open(self.out, "rb") as f:
            self.assertEqual(f.read(), b"OLD")
        self.assertEqual(os.listdir(self.tmp.name), [os.path.basename(self.out)])   # 임시 파일 남지 않음

    def test_verify_mismatch_keeps_old(self):
        with mock.patch.object(tt, "_read_back", return_value=([("s", [["다른 값"]])], 0)):
            with self.assertRaises(tt.TextTidyError):
                tt.save_xls_verified([("s", [["새 값"]])], self.out)
        with open(self.out, "rb") as f:
            self.assertEqual(f.read(), b"OLD")

    def test_same_file(self):
        self.assertTrue(tt.same_file(self.out, self.out.upper()))


class GuiConstants(unittest.TestCase):
    def test_platform_registered(self):
        import file_splitter_gui as fsg
        self.assertIn("단순 텍스트 정리", fsg.PLATFORMS)
        self.assertIn("단순 텍스트 정리", fsg.IMPLEMENTED_PLATFORMS)
        self.assertEqual(fsg.PLATFORM_SUPPORTED_MODES["단순 텍스트 정리"], [fsg.MODES[0]])
        self.assertEqual(fsg.PLATFORM_SUPPORTED_MODES["큐텐"], fsg.MODES)   # 기존 그대로


if __name__ == "__main__":
    unittest.main()
