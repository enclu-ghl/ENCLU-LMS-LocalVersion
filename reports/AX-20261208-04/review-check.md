# AX-20261208-04 review-check (Claude)

Codex 검토(`review.md`) 2건 — 코드로 확인, 모두 타당 → 수정·재시험.

## 1. 높음 — 표 적용 전 마스터 코드 무제한 시도: **타당, 수정**
- 확인: `login(tables=False)`가 실패 확인·기록 없이 마스터 코드를 비교했다(표가 없으면 기록할 곳이 없음).
- 수정: 표가 없으면 **마스터 코드도 거절**("계정 표가 아직 준비되지 않아…"). 표 없는 마스터 세션(`auth_master_fp`) 경로 삭제.
  표 없이 마스터로 들어가도 계정 화면은 "표 없음" 안내뿐이라 잃는 기능 없음. 강제 꺼짐(`WEB_LOGIN_REQUIRED=0`)이면 지금처럼 누구나 사용.
  → 이행 순서: 표 적용 → 마스터 로그인·직원 코드 발급 → 강제 켬. 강제 켠 뒤 표가 없으면 아무도 못 들어감(닫힌 쪽 실패).
- 시험: `test_no_tables_rejects_everyone`, AppTest "표 없음: 마스터 코드도 거절", "표 없음 + 강제 꺼짐: 지금처럼 사용".

## 2. 중간 — 동시 요청으로 실패 제한 우회: **타당, 수정**
- 확인: 실패 조회(`_ip_fails`)와 실패 기록(INSERT) 사이에 같은 IP를 묶는 잠금이 없었다.
- 수정: `lock_ip()` = `pg_advisory_xact_lock(hashtext('enclu_auth_login:'+ip))`를 조회 전에 잡는다. 트랜잭션(커밋)까지 유지되므로 같은 IP 시도는 하나씩 처리.
  다른 IP는 영향 없음.
- 시험: `test_same_ip_login_serialized` — 다른 연결에서 같은 IP 잠금은 `lock_timeout` 300ms 안에 실패, 다른 IP는 통과.

## 재시험 결과 (실행함)
- `test_auth_logic` + `test_auth_pg` + `test_manpower_logic` 62개 OK (AUTH_PG_TEST=1, TEMP 표·롤백)
- `tests/apptest_auth.py` 33개 OK (TEMP 표 + READ ONLY 세션, 운영 표 무변경 확인)
- 전체 단위 시험 discover: 작업 브랜치 폴더에서는 `test_manpower_pg` 1건이 `../reports` 경로를 못 찾음(폴더 위치 문제, 운영 폴더에서는 통과)

## 실행 안 함
- 실제 브라우저 쿠키(새로고침·새 탭·브라우저 재시작) — 운영 DB에 표를 만든 뒤 시험 계정으로 확인 예정(승인 필요)
- 프록시 뒤 IP 판정 — 현재 서버는 Streamlit 직접 서빙(프록시 없음)이라 `st.context.ip_address`가 접속 기기 IP
