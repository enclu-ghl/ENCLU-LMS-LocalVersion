# AX-20261209-03 review-check (Claude)

| # | Codex 지적 | 판정 | 처리 |
|---|---|---|---|
| 1 | 권한을 보기 전용으로 바꾼 직후, 열어 둔 화면의 체크 콜백이 지난 실행의 권한(wp_ro=False)으로 한 번 저장될 수 있음 | **맞음** — Streamlit 콜백은 본문 재실행 전에 돌아 `AUTH`·`wp_ro`가 이전 값. (같은 이유로 '사용 중지' 직후 한 번도 해당) | `wp_write`가 쓰기 트랜잭션 안에서 `resolve_token`으로 현재 권한을 다시 읽어, 토큰 무효·카드 없음·보기 전용이면 `WeeklyError`로 거절. apptest_auth 6-1에 "화면을 연 뒤 보기 전용으로 바꾸고 체크" 시나리오 추가 — 수정 전에는 READ ONLY 세션에 쓰기를 시도해 예외가 나므로 실패하는 시험 |
| 2 | 직접 정한 코드로 재발급한 뒤 '코드 숨기기'를 눌러도 재발급 입력 칸에 코드가 남음 | **맞음** | 재발급 성공 시 입력 칸·확인 체크 상태를 지우고 rerun. 직원 추가 폼은 원래 `clear_on_submit=True`. 비밀번호형 입력은 마스터가 오타를 확인해야 해서 적용하지 않음 |

## 실행한 시험
- `tests/test_auth_logic.py` + `tests/test_auth_pg.py` (AUTH_PG_TEST=1): 40 OK
- 웹 단위 전체 `unittest discover`: 225 OK (PG 시험 70개는 환경변수 없이 건너뜀 — 위·아래에서 따로 실행)
- `tests/test_weekly_logic.py` (WEEKLY_PG_TEST=1): 16 OK
- `tests/apptest_auth.py`: 실패 0 (6-1 지정 코드 발급·중복 거절·보기 전용 메뉴/체크 잠금·지정 코드 재발급·입력 칸 비움·권한 변경 직후 체크 거절 포함)
- `tests/apptest_actor.py`: 실패 0

## 실행하지 못한 시험
- 실제 브라우저 두 개로 권한 변경 직후 체크(AppTest로 같은 흐름만 재현)
