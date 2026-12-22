import unittest

from PIL import Image

from ship_print import PrinterInfo, PrintError, check_fits, send, to_dib

img = Image.new("1", (719, 480), 1)


class FakeBackend:
    def __init__(self, fail_on_draw=0):
        self.calls, self.fail_on_draw, self.draws = [], fail_on_draw, 0

    def start_doc(self, *a):
        self.calls.append("start_doc")

    def start_page(self):
        self.calls.append("start_page")

    def draw(self, image):
        self.calls.append("draw")
        self.draws += 1
        if self.draws == self.fail_on_draw:
            raise OSError("용지 걸림")

    def end_page(self):
        self.calls.append("end_page")

    def end_doc(self):
        self.calls.append("end_doc")

    def abort(self):
        self.calls.append("abort")


class PrintTest(unittest.TestCase):
    def test_send_order(self):
        b = FakeBackend()
        self.assertEqual(send("P", [img, img], "t", (90, 60), backend=b), 2)
        self.assertEqual(b.calls, ["start_doc", "start_page", "draw", "end_page",
                                   "start_page", "draw", "end_page", "end_doc"])

    def test_abort_on_error(self):
        b = FakeBackend(fail_on_draw=2)
        with self.assertRaises(PrintError):
            send("P", [img, img], "t", (90, 60), backend=b)
        self.assertEqual(b.calls[-1], "abort")
        self.assertNotIn("end_doc", b.calls)

    def test_abort_when_drawing_label_fails(self):   # 라벨을 만드는 쪽에서 오류가 나도 취소
        def pages():
            yield img
            raise ValueError("상품 없음")
        b = FakeBackend()
        with self.assertRaises(PrintError):
            send("P", pages(), "t", (90, 60), backend=b)
        self.assertEqual(b.calls[-1], "abort")

    def test_nothing_to_print(self):                 # 빈 출력으로 종이를 내지 않는다
        b = FakeBackend()
        self.assertEqual(send("P", [], "t", (90, 60), backend=b), 0)
        self.assertEqual(b.calls, [])

    def test_too_small_paper(self):
        check_fits(PrinterInfo("P", 203, (703, 470)), (719, 480), 16)
        with self.assertRaises(PrintError):
            check_fits(PrinterInfo("P", 203, (600, 480)), (719, 480), 16)

    def test_uneven_unprintable_edge(self):          # 못 찍는 가장자리가 한쪽에 치우침
        with self.assertRaises(PrintError):
            check_fits(PrinterInfo("P", 203, (703, 470), (20, 0)), (719, 480), 16)
        with self.assertRaises(PrintError):
            check_fits(PrinterInfo("P", 203, (719, 460), (0, 20)), (719, 480), 16)
        check_fits(PrinterInfo("P", 203, (687, 448), (16, 16)), (719, 480), 16)

    def test_white_stays_white(self):                # 흑백 그림의 흰색이 검게 인쇄되던 오류
        im = Image.new("1", (64, 4), 1)
        im.putpixel((0, 3), 0)
        data = to_dib(im).tobytes()
        self.assertEqual((data.count(255), data.count(0)), (64 * 4 - 1, 1))


if __name__ == "__main__":
    unittest.main()