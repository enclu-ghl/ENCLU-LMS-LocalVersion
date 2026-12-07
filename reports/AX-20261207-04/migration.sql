-- AX-20261207-04 비품 '사용자'(담당 직원 또는 '팀 공동') 칸 추가
-- 실행 전: pg_dump 백업 + 사용자 승인. 테이블 소유자(enclu_app)로 실행.
-- 앱은 이 칸이 없으면 '사용자' 입력·표시를 숨기고 나머지는 그대로 동작한다.

BEGIN;
ALTER TABLE equipment_items ADD COLUMN IF NOT EXISTS user_name text;
COMMENT ON COLUMN equipment_items.user_name IS '사용자: 담당 직원 이름 또는 팀 공동 (AX-20261207-04)';
COMMIT;

-- 확인
-- SELECT column_name, data_type FROM information_schema.columns
--  WHERE table_name = 'equipment_items' AND column_name = 'user_name';

-- 되돌리기 (입력된 사용자 값은 사라짐)
-- ALTER TABLE equipment_items DROP COLUMN IF EXISTS user_name;
