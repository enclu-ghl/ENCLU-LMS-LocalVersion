-- AX-20261217-02 팀원↔계정 연결 · 출고 외 작업 표시 이력 (적용 전 전체 pg_dump + 사용자 승인 필요)
-- 소유자: 웹앱 .env의 접속 계정으로 적용(기존 wp_member·data_change_history와 같은 소유자).
-- 실제 계정-팀원 연결값은 이 파일에 넣지 않는다(실명·계정이 공개 저장소에 남지 않게) — 적용 후 일회성 스크립트로 사용자 확인을 받아 넣는다.
-- 되돌리기:
--   ALTER TABLE public.wp_member DROP COLUMN account_id;   (인덱스도 같이 사라짐)
--   data_change_history 제약은 mp_daily_dong 이력이 없을 때만 아래 목록에서 'mp_daily_dong'을 빼고 다시 만든다.
-- 적용: psql -f (UTF-8 파일 그대로)
BEGIN;

-- ① 팀원 ↔ 로그인 계정 (NULL = 연결 안 됨: 현장 공용 PC·계정 없는 팀원). 계정 하나에 팀원 하나.
ALTER TABLE public.wp_member
    ADD COLUMN account_id bigint REFERENCES public.auth_account(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX wp_member_account_id_key ON public.wp_member (account_id) WHERE account_id IS NOT NULL;

-- ② 출고 외 작업 표시 변경 이력을 기존 data_change_history에 남길 수 있게 대상 표 목록에 추가
ALTER TABLE public.data_change_history DROP CONSTRAINT data_change_history_table_name_check;
ALTER TABLE public.data_change_history ADD CONSTRAINT data_change_history_table_name_check
    CHECK (table_name = ANY (ARRAY['manpower_log', 'uph_historical_summary', 'sales_channel_dong_mapping',
                                   'alloc_picking_zone', 'order_status_log', 'mp_daily_dong']));

COMMIT;
