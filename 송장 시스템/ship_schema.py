"""송장 시스템 표 만들기 (AX-20261029-01 3단계).

  py -3 ship_schema.py            무엇을 만드는지 보여 주기만 함
  py -3 ship_schema.py --apply    표 만들기 (운영 DB는 백업과 사용자 승인 후에만)
  py -3 ship_schema.py --box      박스 규격 표(ship_box)만 더 만들기
  py -3 ship_schema.py --batch    송장 표에 등록 시간·묶음 이름 칸만 더하기
  py -3 ship_schema.py --drop     표 지우기 (출력 기록이 있으면 거부)

새 표만 만들고 기존 표는 바꾸지 않는다. 받는 사람 정보를 넣을 칸은 없다.
"""
from __future__ import annotations

import argparse
import sys

TABLES = ("ship_event", "ship_print_log", "ship_print_job", "ship_waybill_line", "ship_waybill", "ship_reprint_reason")

DDL = """
CREATE TABLE ship_waybill (
    tracking_no  text PRIMARY KEY CHECK (tracking_no ~ '^K[0-9]{13}$'),
    brand        text NOT NULL,
    dong         text NOT NULL DEFAULT '',
    market       text NOT NULL DEFAULT '',
    service      text NOT NULL DEFAULT '',
    region       text NOT NULL DEFAULT '',
    orders       text[] NOT NULL,
    cart_no      text NOT NULL DEFAULT '',
    content_hash text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   text NOT NULL,
    updated_at   timestamptz,
    updated_by   text,
    excluded_at  timestamptz,
    excluded_by  text,
    registered_at timestamp,
    batch        text NOT NULL DEFAULT ''
);
CREATE INDEX ship_waybill_created ON ship_waybill (created_at);

CREATE TABLE ship_waybill_line (
    tracking_no text NOT NULL REFERENCES ship_waybill ON DELETE CASCADE,
    line_no     int  NOT NULL,
    location    text NOT NULL DEFAULT '',
    name        text NOT NULL,
    option_code text NOT NULL DEFAULT '',
    qty         int  NOT NULL CHECK (qty > 0),
    is_gift     boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tracking_no, line_no)
);

CREATE TABLE ship_reprint_reason (
    reason  text PRIMARY KEY,
    counted boolean NOT NULL,
    active  boolean NOT NULL DEFAULT true,
    sort_no int NOT NULL DEFAULT 0
);
INSERT INTO ship_reprint_reason (reason, counted, sort_no) VALUES
    ('박스 변경', true, 1), ('송장 파손', true, 2), ('시책 미적용', true, 3),
    ('용지 걸림', false, 4), ('출력 문제(흐림·잘림)', false, 5);

CREATE TABLE ship_print_job (
    id         bigserial PRIMARY KEY,
    kind       text NOT NULL CHECK (kind IN ('batch', 'single')),
    plan       text[] NOT NULL,
    printer    text NOT NULL,
    paper      text NOT NULL,
    item_sort  text NOT NULL,
    pc         text NOT NULL,
    actor      text NOT NULL,
    status     text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'stopped', 'done')),
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at   timestamptz
);

CREATE TABLE ship_print_log (
    id          bigserial PRIMARY KEY,
    tracking_no text NOT NULL REFERENCES ship_waybill,
    job_id      bigint NOT NULL REFERENCES ship_print_job,
    seq         int NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('first', 'resume', 'reprint')),
    reason      text,
    counted     boolean NOT NULL DEFAULT false,
    unconfirmed boolean NOT NULL DEFAULT false,
    status      text NOT NULL DEFAULT 'sending' CHECK (status IN ('sending', 'sent')),
    actor       text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    sent_at     timestamptz,
    CHECK ((kind = 'reprint') = (reason IS NOT NULL)),
    CHECK (kind = 'reprint' OR NOT counted)
);
CREATE UNIQUE INDEX ship_print_log_one_first ON ship_print_log (tracking_no) WHERE kind = 'first';
CREATE INDEX ship_print_log_tracking ON ship_print_log (tracking_no);
CREATE INDEX ship_print_log_job ON ship_print_log (job_id);

CREATE TABLE ship_event (
    id          bigserial PRIMARY KEY,
    kind        text NOT NULL,
    tracking_no text,
    detail      jsonb NOT NULL DEFAULT '{}',
    actor       text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ship_event_tracking ON ship_event (tracking_no);
"""


BOX_DDL = """
CREATE TABLE ship_box (
    name       text PRIMARY KEY,
    width      numeric NOT NULL CHECK (width > 0),
    depth      numeric NOT NULL CHECK (depth > 0),
    height     numeric NOT NULL CHECK (height > 0),
    active     boolean NOT NULL DEFAULT true,
    updated_at timestamptz NOT NULL DEFAULT now()
);
"""


def add_batch(conn) -> None:
    """2026-12-23 전에 만든 송장 표에 칸 두 개를 더한다. 이미 있으면 아무것도 바꾸지 않는다."""
    with conn, conn.cursor() as cur:
        cur.execute("ALTER TABLE ship_waybill ADD COLUMN IF NOT EXISTS registered_at timestamp, ADD COLUMN IF NOT EXISTS batch text NOT NULL DEFAULT ''")


def add_box(conn) -> None:
    """박스 규격 표를 만들고 기본 규격을 넣는다. 없어도 프로그램은 기본 규격으로 돌아간다."""
    from ship_box import DEFAULT_SIZES
    with conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('ship_box') IS NOT NULL")
        if cur.fetchone()[0]:
            raise RuntimeError("이미 있는 표: ship_box. 아무것도 바꾸지 않았습니다.")
        cur.execute(BOX_DDL)
        for name, size in DEFAULT_SIZES.items():
            cur.execute("INSERT INTO ship_box (name, width, depth, height) VALUES (%s, %s, %s, %s)", (name, *size))


def existing(cur) -> list[str]:
    cur.execute("SELECT t FROM unnest(%s::text[]) t WHERE to_regclass('public.' || t) IS NOT NULL", (list(TABLES),))
    return [r[0] for r in cur.fetchall()]


def create(conn) -> None:
    with conn, conn.cursor() as cur:                       # 하나라도 실패하면 전부 되돌아간다
        found = existing(cur)
        if found:
            raise RuntimeError(f"이미 있는 표: {', '.join(found)}. 아무것도 바꾸지 않았습니다.")
        cur.execute(DDL)


def drop(conn) -> None:
    with conn, conn.cursor() as cur:
        found = existing(cur)
        if "ship_print_log" in found:
            cur.execute("SELECT count(*) FROM ship_print_log")
            n = cur.fetchone()[0]
            if n:
                raise RuntimeError(f"출력 기록이 {n:,}건 있어 지우지 않았습니다.")
        for t in TABLES:
            if t in found:
                cur.execute(f"DROP TABLE {t}")
        cur.execute("DROP TABLE IF EXISTS ship_box")


def main() -> None:
    parser = argparse.ArgumentParser(description="송장 시스템 표")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true")
    group.add_argument("--box", action="store_true")
    group.add_argument("--batch", action="store_true")
    group.add_argument("--drop", action="store_true")
    args = parser.parse_args()
    from ship_db import connect
    conn = connect()
    try:
        if args.apply:
            create(conn)
            print("만들었습니다:", ", ".join(TABLES))
        elif args.batch:
            add_batch(conn)
            print("더했습니다: ship_waybill.registered_at, batch")
        elif args.box:
            add_box(conn)
            print("만들었습니다: ship_box")
        elif args.drop:
            drop(conn)
            print("지웠습니다.")
        else:
            with conn, conn.cursor() as cur:
                print("만들 표:", ", ".join(TABLES), "\n지금 있는 표:", ", ".join(existing(cur)) or "없음")
    except RuntimeError as e:
        sys.exit(str(e))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
