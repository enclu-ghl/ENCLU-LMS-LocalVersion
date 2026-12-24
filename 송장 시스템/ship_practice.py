"""송장 시스템 연습 모드 — 이미 배송된 파일로도 저장·출력·이어 뽑기·재출력을 해 본다 (AX-20261029-01).

실행: py -3 ship_practice.py
이 PC에 임시 DB를 잠깐 띄워 쓰고 닫으면 지운다. 운영 DB에는 아무것도 저장하지 않는다(동·피킹존만 읽는다).
이지어드민 상태는 모두 '정상'으로 본다. 나오는 라벨에는 모두 '연습용'이 찍힌다.
"""
from __future__ import annotations

import tkinter as tk
import unittest
from tkinter import messagebox, ttk
from typing import Iterable, Iterator

from PIL import Image, ImageDraw

import ship_main
import ship_schema
import ship_store as store
from ship_app import FONT
from ship_db import DbError, connect
from ship_render import _font, mm_px


class PracticeSession:
    name = "연습"

    def verify(self, conn):
        pass

    def is_leader(self, cur):
        return True


def stamp(pages: Iterable[Image.Image], dpi: int) -> Iterator[Image.Image]:
    """맨 아랫줄에서 글자가 없는 가장 넓은 자리에 검은 바탕 '연습용'을 찍는다. 장 번호·날짜를 가리지 않는다."""
    for page in pages:
        page = page.copy()
        y1 = page.height - mm_px(1.6, dpi)
        y0, left = y1 - mm_px(4, dpi), round(page.width * 0.15)
        strip = page.crop((left, y0, round(page.width * 0.85), y1 + 1)).convert("L")
        run = best = (0, 0)                                    # (시작, 폭)
        for x in range(strip.width):
            blank = strip.crop((x, 0, x + 1, strip.height)).getextrema()[0] == 255
            run = (run[0], run[1] + 1) if blank else (x + 1, 0)
            best = max(best, run, key=lambda r: r[1])
        gap = mm_px(0.4, dpi)
        size = min(mm_px(2.8, dpi), (best[1] - 4 * gap) // 3)      # 세 글자가 들어갈 크기
        if size >= 8:
            mid, half = left + best[0] + best[1] // 2, (3 * size) // 2 + gap
            draw = ImageDraw.Draw(page)
            draw.rectangle((mid - half, y0, mid + half, y1), fill=0)
            draw.text((mid, (y0 + y1) // 2), "연습용", font=_font(size, True), fill=1, anchor="mm")
        yield page


def copy_boxes(conn) -> None:
    """운영의 박스 자료를 읽어 임시 DB에 옮긴다. 읽지 못하면 박스 없이 연습한다."""
    from psycopg2 import Error
    from psycopg2.extras import execute_values
    with conn, conn.cursor() as cur:
        cur.execute("CREATE TABLE box_combinations (combo_key text PRIMARY KEY, box_name text NOT NULL, updated_at timestamp DEFAULT now());"
                    "CREATE TABLE products (product_code text PRIMARY KEY, width numeric, depth numeric, height numeric, updated_at timestamp DEFAULT now())")
        try:
            real = connect()
        except DbError:
            return
        try:
            real.set_session(readonly=True)
            with real.cursor() as src:
                for table, columns in (("box_combinations", "combo_key, box_name, updated_at"), ("products", "product_code, width, depth, height, updated_at")):
                    src.execute(f"SELECT {columns} FROM {table}")
                    execute_values(cur, f"INSERT INTO {table} ({columns}) VALUES %s", src.fetchall(), page_size=5000)
        except Error:
            pass
        finally:
            real.close()


class Practice(ship_main.Main):
    def __init__(self, root, server):
        self.server = server
        conn = server.connect()
        with conn, conn.cursor() as cur:
            cur.execute("CREATE TABLE order_status_log (id bigserial PRIMARY KEY, invoice_no text, status text, cs_status text, "
                        "is_hold boolean, detected_at timestamptz DEFAULT now())")
        ship_schema.create(conn)
        conn.close()
        super().__init__(root)
        root.title("송장 시스템 — 연습 모드")

    def _connect(self):
        return self.server.connect()

    def _sender(self, printer, paper):
        dpi, send = ship_main.open_sender(printer, paper)
        return dpi, lambda pages, name: send(stamp(pages, dpi), name + " 연습")

    def _login_screen(self):
        tk.Label(self.root, text="연습 모드 — 운영 기록에 남지 않습니다. 나온 라벨은 발송에 쓰지 말고 버리세요.", bg="#8A5A00", fg="white",
                 font=(FONT, 12, "bold"), pady=6).pack(fill="x")
        self.login = ttk.Frame(self.root)
        self.status = tk.StringVar()

        def work(conn):
            copy_boxes(conn)
            ship_schema.add_box(conn)
            with conn, conn.cursor() as cur:
                return PracticeSession(), True, store.reasons(cur)
        self.task(work, self.enter)

    def _save(self, conn, waybills, dongs, overwrite):
        result = store.save(conn, waybills, dongs, self.session.name, overwrite)
        with conn, conn.cursor() as cur:
            cur.execute("INSERT INTO order_status_log (invoice_no, status, cs_status, is_hold) SELECT tracking_no, '송장', '정상', false FROM ship_waybill w "
                        "WHERE NOT EXISTS (SELECT 1 FROM order_status_log o WHERE o.invoice_no = w.tracking_no)")
        return result

    def _logout(self, conn, session):
        pass


def main():
    root = tk.Tk()
    try:
        from tests.temp_pg import server
        Practice(root, server())
    except (unittest.SkipTest, OSError, ImportError) as e:
        root.withdraw()
        messagebox.showerror("연습 모드", f"이 PC에서는 연습 모드를 열 수 없습니다.\n{e}")
        return
    root.mainloop()


if __name__ == "__main__":
    main()
