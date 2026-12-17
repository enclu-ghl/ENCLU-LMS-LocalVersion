# AX-20261217-03 review-check (Claude, 2026-12-17)

## Codex 지적 1건 — 수용, 수정함
- (낮음) 기준재고·실사가 모두 비고 오류 스캔만 있을 때 전체 초기화하면 보관본이 없어 지운 건수가 남지 않음 → **타당.**
  수정: `archive_and_reset`이 이 경우 요약 행 하나(`session_name='(오류 스캔만)'`, 건수만)를 만든다. 시험 `test_reset_only_invalid_scans_keeps_count` 추가.
  화면: 기준재고 없음 경고는 실사 원본이 있을 때만 표시(오류 스캔만 보관본에서 잘못 뜨지 않게).

## 구현 기록 (plan-check 2절 반영)
- 새 모듈 `inventory_archive.py`(커서 인자, commit 없음), `app.py` 세 삭제 경로(3699·3712·3772 근처) → 보관 후 삭제, 결과 리포트 하단 '🗄️ 지난 회차'.
- 회차 실사 삭제 = `session|이름` advisory 배타 잠금, 전체 단위 = `LOCK TABLE ... IN EXCLUSIVE MODE`(오류 스캔 표 포함).
- 보관 표 존재 확인은 `to_regclass('inventory_archive')`(조회와 같은 이름 해석 — AppTest에서 `public.` 고정 버그 발견·수정).

## 시험 (실행한 것)
- `tests/test_inventory_archive.py` 13건(순수 3 + PG 10, `INV_ARCHIVE_PG_TEST=1`) 통과.
- 전체 `py -3 -B -m unittest discover -s tests`(PG 플래그 8개 켬) **277건 통과**, 건너뜀 없음.
- `tests/apptest_inventory_archive.py`(실제 app.py, READ ONLY 세션 + TEMP 표): 실사 삭제 클릭 → 보관·삭제, 지난 회차 지표·표·엑셀, 전체 초기화 보관 — **실패 0**.
- `tests/apptest_actor.py` 실패 0, `tests/apptest_auth.py` 실패 0.
  - apptest_auth에서 1건 실패를 발견 → 원인은 **시험 격리 문제**(운영 `wp_member`를 그대로 읽어, AX-20261217-02 운영 연결 뒤 가상 계정 id가 운영 팀장 계정 id와 겹침).
    시험이 빈 TEMP `wp_member`를 쓰도록 수정. 제품 코드 문제 아님.

## 실행하지 못한 것
- 두 연결 동시 경합 시험(이 PC는 운영 DB뿐, TEMP 표는 연결마다 따로) → 표 잠금이 실제로 잡히는지(`pg_locks`) 시험으로 대체.
- 운영 화면 확인(운영 적용 전).

## 운영 적용 (사용자 승인 필요)
1. 전체 pg_dump → 2. `migration.sql` 적용(새 표 3개) → 3. 웹앱 재시작(새 모듈) → 4. 결과 리포트 '지난 회차' 빈 목록 확인.
- 지금 운영 app.py는 이미 새 코드(폴더 직접 실행). 표 적용 전에는 '보관 기능 준비 중'이 보이고 세 삭제 버튼은 오류로 아무것도 지우지 않는다(재고조사 데이터 0행이라 영향 없음).

## 운영 적용 기록 (12-17 18:21~, 사용자 승인)
- 백업 `pre_AX-20261217-03_20261217_1821.sql.gz` 39.9MB, COPY 표 48개, 정상 종료 표시 확인(BACKUP_DIR).
- `migration.sql` 적용: 새 표 3개(기존 표와 같은 소유자), 외래키 2개, 보관 0행.
- 웹앱 재시작(이전 프로세스 종료 → 예약 작업 시작), health ok. 운영 DB에서 `to_regclass('inventory_archive')` 확인·`list_archives` 0건(읽기 전용).
- 로그 끝부분 오류는 재시작 때 끊긴 브라우저 연결(ConnectionResetError)뿐. 로그인 후 화면은 사용자 확인 필요.
- 되돌리기: 웹 코드 이전 판으로 → 재시작 → (필요 시) `DROP TABLE public.inventory_archive_raw, public.inventory_archive_result, public.inventory_archive;` — 보관본도 사라지므로 먼저 백업.