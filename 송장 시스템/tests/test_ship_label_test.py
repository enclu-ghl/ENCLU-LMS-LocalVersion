import contextlib
import io
import unittest
from unittest import mock

from ship_label_test import judge_scan, main, scan_session


class ToolTest(unittest.TestCase):
    def test_judge(self):
        e = {"K0000000000001"}
        cases = {"K0000000000001": "정상", " K0000000000001\r\n": "정상",
                 "K0000000000002": "다른 번호", "ㅏ0000000000001": "한/영 확인",
                 "k0000000000001": "한/영 확인", "K123": "형식 오류", "": "형식 오류"}
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(judge_scan(raw, e), want)

    def test_print_needs_yes(self):
        with mock.patch("ship_label_test.send") as s, contextlib.redirect_stdout(io.StringIO()):
            main(["print", "--printer", "P", "--count", "5"])
        s.assert_not_called()

    def test_count_limit(self):
        for extra in (["--count", "301"], ["--count", "0"], ["--count", "300", "--items", "31"]):
            with self.subTest(extra=extra), mock.patch("ship_label_test.send") as s, \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["print", "--printer", "P", "--yes", *extra])
            s.assert_not_called()

    def run_scan(self, plan, answers):
        it = iter(answers)
        with contextlib.redirect_stdout(io.StringIO()):
            return [r[:4] for r in scan_session(plan, lambda prompt: next(it))]

    def test_scan_every_sheet(self):                 # 같은 번호가 3장이면 3장 모두 읽어야 끝남
        no = "K0000000000001"
        plan = [(no, i, 3) for i in (1, 2, 3)]
        self.assertEqual(self.run_scan(plan, [no, no, no]),
                         [[no, f"{i}/3", "정상", 1] for i in (1, 2, 3)])

    def test_scan_retry_and_unreadable(self):        # 두 번째에 읽힌 장, 끝내 못 읽은 장
        a, b = "K0000000000001", "K0000000000002"
        self.assertEqual(self.run_scan([(a, 1, 1), (b, 1, 1)], ["K12", a, ""]),
                         [[a, "1/1", "정상", 2], [b, "1/1", "못 읽음", 1]])

    def test_scan_quit(self):                        # 중간에 끝내면 남은 장은 '안 함'
        a, b = "K0000000000001", "K0000000000002"
        self.assertEqual([r[2] for r in self.run_scan([(a, 1, 1), (b, 1, 1)], [a, "q"])],
                         ["정상", "안 함"])


if __name__ == "__main__":
    unittest.main()