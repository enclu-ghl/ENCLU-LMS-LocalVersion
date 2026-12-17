-- AX-20261217-01 인력 시뮬레이션 2차 1단계 — 일별 집계 표 2개 (적용 전 전체 pg_dump + 사용자 승인 필요)
-- 기존 표는 바꾸지 않는다(원천 order_status_log·manpower_log·uph_historical_summary·mp_plan은 읽기만).
-- 소유자: 웹앱 .env의 접속 계정으로 적용해 기존 mp_* 표와 같은 소유자가 되게 한다(적용 후 pg_tables로 확인).
-- 새 인덱스 없음: 배송일 조회는 기존 idx_osl_delivery_datetime을 KST 자정 범위식으로 쓴다(plan-check 2절).
-- 되돌리기: DROP TABLE public.mp_daily_vendor, public.mp_daily_dong;
-- 적용: psql -f (UTF-8 파일 그대로, -c로 한글 넘기지 말 것)
BEGIN;

-- ① 날짜 × 동 × 업체 — 그날 배송 완료(UPH 현황판 '완료'와 같은 정의: 배송 원천 행, 취소 제외, 배송일 KST).
--    원본 로그가 정리(삭제)되기 전에만 다시 계산한다. 정리된 날짜의 행은 그대로 보존.
CREATE TABLE public.mp_daily_vendor (
    work_date             date    NOT NULL,
    dong                  text    NOT NULL CHECK (btrim(dong) <> ''),
    channel_name          text    NOT NULL CHECK (btrim(channel_name) <> ''),
    completed_count       integer NOT NULL CHECK (completed_count >= 0),       -- 송장번호 distinct
    piece_count           integer NOT NULL CHECK (piece_count >= 0),           -- 수량 합
    multi_invoice_count   integer NOT NULL CHECK (multi_invoice_count >= 0),   -- 정규화 상품 키 2개 이상 송장
    cs_hold_invoice_count integer NOT NULL CHECK (cs_hold_invoice_count >= 0), -- 행 하나라도 CS(정상 아님) 또는 보류
    built_at              timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (work_date, dong, channel_name)
);

-- ② 날짜 × 동 — 완료·인시·인원·확정 기록. NULL = 기록 없음(0으로 가장하지 않음).
CREATE TABLE public.mp_daily_dong (
    work_date           date    NOT NULL,
    dong                text    NOT NULL CHECK (btrim(dong) <> ''),
    completed_live      integer CHECK (completed_live >= 0),       -- 현황판과 같은 원천 값 (원천 없으면 NULL)
    piece_live          integer CHECK (piece_live >= 0),
    completed_effective integer CHECK (completed_effective >= 0),  -- 일자별 UPH 화면 ④와 같은 우선순위 값
    completed_source    text CHECK (completed_source IN ('수기 보정', '실시간 로그', '자동 요약')),
    man_hours           numeric(10, 3) CHECK (man_hours >= 0),      -- 인원 기록 없으면 NULL
    hours_ok            boolean NOT NULL DEFAULT false,            -- 마감·중지로 끝나 인시가 온전한가
    hours_note          text    NOT NULL DEFAULT '',
    is_closed           boolean,                                   -- 마지막 기록이 '마감'
    max_workers         integer CHECK (max_workers >= 0),          -- 마감·중지 제외 최대 인원
    event_count         integer NOT NULL DEFAULT 0 CHECK (event_count >= 0),
    plan_id             bigint,                                    -- 그날 최종 확정 mp_plan.id (외래키 없음 — 이력 보존용)
    long_workers        integer CHECK (long_workers >= 0),
    short_workers       integer CHECK (short_workers >= 0),
    source_intact       boolean NOT NULL,                          -- 집계 당시 원본 로그가 온전했나
    non_shipping_work   boolean,                                   -- 출고 외 작업 표시(2분기, 팀장 권한). 재집계가 덮어쓰지 않음
    non_shipping_note   text    NOT NULL DEFAULT '',
    built_at            timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (work_date, dong)
);

COMMIT;
