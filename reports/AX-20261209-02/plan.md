# AX-20261209-02 — 주간 계획 할일을 다른 주로 옮기기

작성: Claude (사용자 12-09 "할일 작성 수정에 일자 수정할 수 있는 건 없네"). 웹 저장소, DB 변경 없음.

## 범위
- `weekly_logic.update_task(..., week_start=None)`: 주(월요일)를 주면 옮김. 옮긴 주의 맨 뒤 순서, 체크 항목은 할일에 붙어 같이 이동, 활동 기록에 `week_start` 변경 남김.
- 막는 경우: 월요일 아님 / 이미 다음 주로 이월된 원본(`carried_to_id`) / 이월받은 사본을 원본 주 이전·같은 주로.
- 화면: 할일 작성 › 수정 탭에 '주 옮기기 (그 주 아무 날짜)' 날짜 칸, 바꾸면 "저장하면 ○ 주로 옮겨집니다" 안내, 저장 후 화면도 그 주로 이동. 이월된 원본은 칸 잠금.

## 시험
- `tests/test_weekly_logic.py::Pg.test_move_week` (WEEKLY_PG_TEST=1, TEMP 표·롤백)
- `tests/apptest_actor.py` 4-1 (수정 탭에서 다음 주로 옮기기)
