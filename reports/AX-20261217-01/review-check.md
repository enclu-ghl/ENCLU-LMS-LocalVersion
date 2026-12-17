# AX-20261217-01 review-check (Claude, 2026-12-17)

Codex `review.md` 4건을 코드·시험으로 확인한 판정. 4건 모두 **수용·수정**.

| # | 지적 | 판정 | 조치 | 시험 |
|---|---|---|---|---|
| 1 (높음) | 로그 정리 전 `check_dates`가 동별 합계만 비교 — 업체 행 누락·지표 차이를 못 잡음 | 수용 | 업체별 행을 원본과 FULL JOIN으로 양방향 대조(행 유무·완료·피스·합포·CS/보류). `vendor_day_sql(by_date=True)`로 같은 집계식 재사용 | `test_check_dates_compares_vendor_rows`(행 삭제·합포 변경·유령 행 각각 잡음) |
| 2 (높음) | 확정 기록에만 있는 동이 집계 대상에서 빠짐 | 수용 | `plan_dongs(snapshot)`를 동 목록에 포함(빈 이름 제외) | `test_plan_only_dong_is_kept`, `test_plan_dongs` |
| 3 (중간) | 21일보다 오래된 날짜 재집계 실패에도 "밤에 맞춰짐" 안내 | 수용 | `refresh_failure_note` — 범위 밖 날짜는 `py daily_agg_job.py --start … --end …` 명령을 안내 | `test_refresh_message` |
| 4 (중간) | `engine.raw_connection()` 실패가 예외 처리 밖 | 수용 | 연결 획득을 try 안으로, 실패 시 정정 성공 + 집계 실패 안내. 오늘 날짜만이면 연결하지 않음 | 화면 경로라 단위 시험 없음(코드 확인) |

실행한 시험: 웹 저장소 전체 252개(모든 PG 플래그) 통과. 실행 못 한 것: 4번의 실제 연결 실패 재현(화면 경로).
