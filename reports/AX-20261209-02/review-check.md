# AX-20261209-02 review-check (Claude)

## Codex 검토 판정
1. **수용 (중간)** 오래된 화면에서 제목·메모만 저장해도 화면이 읽은 옛 주가 이동 요청으로 전달돼, 다른 사람이 옮긴 할일이 되돌아감.
   → `update_task(..., expected_week)` 추가: 화면이 읽은 주와 DB 주가 다르면 거부("그 사이 다른 사람이 옮겼습니다").
   화면은 주를 실제로 바꿨을 때만 `week_start`를 넘김. 시험 `test_move_conflict_and_order`.
2. **수용 (낮음)** '옮긴 주의 맨 뒤'는 정렬이 우선순위 먼저라 같은 우선순위 안의 맨 뒤 — 설명 수정, 시험에 우선순위 순서 확인 추가.

## 실행한 시험
- `WEEKLY_PG_TEST=1 tests.test_weekly_logic` 16개 OK (TEMP 표·롤백) — 새 시험 2개 포함
- 웹 전체 단위 시험 OK (68 skipped)
- `tests/apptest_actor.py` 실패 0 (수정 탭에서 다음 주로 옮기기·화면 이동 포함), `tests/apptest_auth.py` 실패 0

## 실행하지 못한 시험
- 두 브라우저 동시 저장 실제 재현(로직 시험으로 대신), 운영 화면에서 실제 옮기기(운영 DB 쓰기라 안 함)
