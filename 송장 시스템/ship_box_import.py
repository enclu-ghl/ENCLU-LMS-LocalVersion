"""상품 크기 엑셀을 박스 자료로 옮기기 (AX-20261029-01).

  py -3 ship_box_import.py 파일.xlsx            무엇이 들어갈지 보여 주기만 함
  py -3 ship_box_import.py 파일.xlsx --apply    넣기 (운영 DB는 백업과 사용자 승인 후에만)

옵션코드·가로·세로·높이 → products, 옵션코드·사용박스 → box_combinations(단품 지정).
이미 있는 값은 바꾸지 않는다. 되돌릴 수 있게 넣은 코드를 ship_event에 남긴다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from openpyxl import load_workbook
from psycopg2.extras import execute_values

COLUMNS = {"code": "옵션코드", "w": "가로", "d": "세로", "h": "높이", "box": "사용박스"}
BLOCKED = re.compile(r"[+*,\s]")                 # 조합을 나타내는 글자가 든 코드는 단품이 아니다


def read(path: str) -> tuple[dict[str, tuple[float, float, float]], dict[str, str], int]:
    """(크기, 단품 박스, 쓰지 못한 줄 수). 같은 코드가 두 번 나오면 먼저 나온 것을 쓴다."""
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(book.worksheets[0].iter_rows(values_only=True))
    finally:
        book.close()
    head = [str(v or "").strip() for v in rows[0]] if rows else []
    at = {k: next((i for i, h in enumerate(head) if h.startswith(name)), None) for k, name in COLUMNS.items()}
    if None in at.values():
        raise ValueError("첫 줄에 옵션코드·가로·세로·높이·사용박스 열이 있어야 합니다.")
    sizes, boxes, bad = {}, {}, 0
    for r in rows[1:]:
        code, box = (str(r[at[k]] if r[at[k]] is not None else "").strip() for k in ("code", "box"))
        if not code:
            continue
        if BLOCKED.search(code):
            bad += 1
            continue
        try:
            size = tuple(float(r[at[k]]) for k in "wdh")
        except (TypeError, ValueError):
            size = (0, 0, 0)
        if all(0 < v <= 200 for v in size):
            sizes.setdefault(code, size)
        elif not box:
            bad += 1
        if box:
            boxes.setdefault(code, box)
    return sizes, boxes, bad


def put(conn, sizes, boxes, actor: str) -> tuple[int, int]:
    """새로 넣은 (크기, 단품 지정) 수. 있는 값은 그대로 둔다."""
    with conn, conn.cursor() as cur:
        a = execute_values(cur, "INSERT INTO products (product_code, width, depth, height) VALUES %s ON CONFLICT DO NOTHING RETURNING product_code",
                           [(c, *s) for c, s in sizes.items()], page_size=5000, fetch=True) if sizes else []
        b = execute_values(cur, "INSERT INTO box_combinations (combo_key, box_name) VALUES %s ON CONFLICT DO NOTHING RETURNING combo_key",
                           list(boxes.items()), page_size=5000, fetch=True) if boxes else []
        cur.execute("INSERT INTO ship_event (kind, detail, actor) VALUES ('box_import', %s, %s)",
                    (json.dumps({"products": [r[0] for r in a], "combos": [r[0] for r in b]}), actor))
    return len(a), len(b)


def main() -> None:
    parser = argparse.ArgumentParser(description="상품 크기 엑셀을 박스 자료로")
    parser.add_argument("path")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    sizes, boxes, bad = read(args.path)
    print(f"크기 {len(sizes):,}종, 단품 지정 {len(boxes):,}종, 쓰지 못한 줄 {bad:,}")
    if not args.apply:
        return
    from ship_db import connect
    conn = connect()
    try:
        a, b = put(conn, sizes, boxes, "자료 옮기기")
    finally:
        conn.close()
    print(f"새로 넣음: 크기 {a:,}종, 단품 지정 {b:,}종 (이미 있던 값은 그대로)")


if __name__ == "__main__":
    sys.exit(main())
