-- AX-20261207-02 인력 분배 시뮬레이션 표 4개 (적용 전 전체 pg_dump + 사용자 승인 필요)
-- 기존 표는 바꾸지 않는다. 되돌리기: DROP TABLE mp_activity, mp_plan, mp_vendor_grade, mp_setting;
-- 적용: psql -f (UTF-8 파일 그대로, -c로 한글 넘기지 말 것)
BEGIN;

-- ① 설정값 (key → JSON 값). 키: short_eff_pct, long_default{B동,D동,F동}, hours{normal,event}, break_min,
--    base_weeks, weights{1..5}, grade_cuts, min_invoices. 없으면 코드 기본값.
CREATE TABLE public.mp_setting (
    key        text PRIMARY KEY CHECK (btrim(key) <> ''),
    value      jsonb NOT NULL,
    updated_by text NOT NULL DEFAULT '',
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- ② 업체 고정 난이도 (설정 화면). 줄이 없으면 자동 판정. 아침 화면의 '오늘만 ▲▼'는 여기 저장하지 않는다.
CREATE TABLE public.mp_vendor_grade (
    channel_name text PRIMARY KEY CHECK (btrim(channel_name) <> ''),
    grade        smallint NOT NULL CHECK (grade BETWEEN 1 AND 5),
    note         text NOT NULL DEFAULT '',
    updated_by   text NOT NULL DEFAULT '',
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- ③ 확정 기록. 같은 날 여러 번 확정하면 줄이 늘고, 마지막(confirmed_at 최신)을 대표로 본다.
--    snapshot: 입력(업체별 건수·적용 단계·장기·단기 총원)·UPH 조회 시각·적용 설정·결과·계산식 버전 — 나중에 그대로 재현용.
CREATE TABLE public.mp_plan (
    id           bigserial PRIMARY KEY,
    work_date    date NOT NULL,
    mode         text NOT NULL CHECK (mode IN ('normal', 'event')),
    short_total  integer NOT NULL CHECK (short_total >= 0),
    snapshot     jsonb NOT NULL,
    confirmed_by text NOT NULL DEFAULT '',
    confirmed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX mp_plan_date_idx ON public.mp_plan (work_date, confirmed_at DESC);

-- ④ 변경 기록 (설정·고정 난이도 변경, 확정). 변경과 같은 트랜잭션으로 쓴다.
CREATE TABLE public.mp_activity (
    id     bigserial PRIMARY KEY,
    at     timestamptz NOT NULL DEFAULT now(),
    actor  text NOT NULL DEFAULT '',
    action text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX mp_activity_at_idx ON public.mp_activity (at DESC);

COMMIT;
