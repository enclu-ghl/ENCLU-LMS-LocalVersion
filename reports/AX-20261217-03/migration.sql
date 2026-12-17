-- AX-20261217-03 재고조사 회차별 결과 보관 — 새 표 3개 (적용 전 전체 pg_dump + 사용자 승인 필요)
-- 기존 inventory_master·stock_count·invalid_scan 구조는 바꾸지 않는다.
-- 소유자: 웹앱 .env의 접속 계정으로 적용해 기존 표와 같은 소유자가 되게 한다(적용 후 pg_tables로 확인).
-- 되돌리기(보관본도 사라짐 — 먼저 백업): DROP TABLE public.inventory_archive_raw, public.inventory_archive_result, public.inventory_archive;
-- 적용: psql -f (UTF-8 파일 그대로)
BEGIN;

-- ① 보관 건 하나 = (삭제 직전) 한 회차의 결과. 같은 회차명이 여러 번 보관될 수 있어 id로 구분.
CREATE TABLE public.inventory_archive (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_name       text    NOT NULL,                 -- 이름 없는 회차는 '(이름 없음)'
    archive_reason     text    NOT NULL CHECK (archive_reason IN ('session_count_delete', 'reset_all', 'master_clear')),
    period_start       timestamp,                        -- 실사 scanned_at 최소 (실사 없으면 NULL)
    period_end         timestamp,                        -- 실사 scanned_at 최대
    master_row_count   integer NOT NULL CHECK (master_row_count >= 0),    -- 원본 기준재고 행 수
    count_row_count    integer NOT NULL CHECK (count_row_count >= 0),     -- 원본 실사 행 수
    result_row_count   integer NOT NULL CHECK (result_row_count >= 0),    -- 결과 표 행 수
    surveyed_row_count integer NOT NULL CHECK (surveyed_row_count >= 0),
    diff_row_count     integer NOT NULL CHECK (diff_row_count >= 0),
    diff_qty_sum       bigint  NOT NULL,                 -- 부호 유지 (실사 - 전산)
    invalid_scan_count integer,                          -- 전체 초기화 때만: 함께 지워진 오류 스캔 건수(전체 기준)
    calc_version       text    NOT NULL,
    archived_by        text    NOT NULL,
    archived_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX inventory_archive_archived_at_idx ON public.inventory_archive (archived_at DESC);

-- ② 결과 표 행 — 당시 화면(build_report)과 같은 값 그대로.
CREATE TABLE public.inventory_archive_result (
    archive_id   bigint  NOT NULL REFERENCES public.inventory_archive(id) ON DELETE CASCADE,
    row_no       integer NOT NULL,
    item_no      text,
    sku          text,
    product_name text,
    barcode      text,
    location     text,
    expiry_label text,                                   -- 날짜·빈값·'(합산)'
    system_qty   integer NOT NULL,
    counted_qty  integer NOT NULL,
    survey_state text    NOT NULL,                       -- 조사완료 / 미조사
    diff         integer NOT NULL,
    diff_rate    numeric(10, 1) NOT NULL,
    note         text    NOT NULL DEFAULT '',
    PRIMARY KEY (archive_id, row_no)
);

-- ③ 원본 행 — 나중에 다시 계산·검증할 수 있게 JSON으로 그대로.
CREATE TABLE public.inventory_archive_raw (
    archive_id bigint  NOT NULL REFERENCES public.inventory_archive(id) ON DELETE CASCADE,
    kind       text    NOT NULL CHECK (kind IN ('master', 'count')),
    row_no     integer NOT NULL,
    data       jsonb   NOT NULL,
    PRIMARY KEY (archive_id, kind, row_no)
);

COMMIT;
