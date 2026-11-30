# AX-20261130-01 review-check (Claude 검증)

Codex `review.md` 2건 — 코드·시험으로 확인.

| # | Codex 지적 | 판정 | 조치 |
|---|---|---|---|
| 1 | 조회가 멈추면(connect_timeout은 접속까지만) `_busy`가 계속 참 → 마지막 빈 집합이 무기한 유지돼 알림 차단 | **타당** — `connect_timeout`은 접속 단계만 제한하는 것 확인 | 접속 옵션 `-c statement_timeout=5000`으로 조회도 5초 제한. `WorkStatus`가 마지막 **성공** 시각을 기록하고 180초(조회 주기 3배) 넘게 성공이 없으면 '모름'→알림 허용. 조회 예외 시에도 `_busy` 해제·`dongs=None`. 시험 `test_hung_query_makes_old_empty_result_stale`·`test_failure_after_success_allows_alert`·`test_query_exception_does_not_stick_busy`·`test_statement_timeout_passed` |
| 2 | 제어판 켠 직후 첫 조회 전 `None`이라 알림 허용 → 야간 오알림 가능 | **부분 타당** — 메커니즘은 맞지만 현재 코드에선 `started_mono`가 제어판이 매크로를 시작할 때만 정해져(`uph_control_panel.py` start) 첫 tick에 이미 30분이 지난 상황이 생기지 않음. 앞으로의 변경에 대비해 막아 둠 | 첫 조회 시작 후 30초는 결과가 없으면 새 멈춤 알림 보류, 그 뒤에도 실패면 '모름'→알림 허용. 시험 `test_first_query_pending_holds_new_alert`·`test_work_status_unknown_allows_alert` 수정 |

## 실행한 시험
- `py -B -m unittest discover -s "UPH 시스템/tests"` → **99개 통과**(작업시간 관련 13개 포함)
- 운영 DB 읽기 전용 실제 조회(`statement_timeout` 옵션 포함): 오늘 작업 중 B·D·F동, 기준 1800초

## 실행하지 못한 것
- 실제 제어판에서 멈춤 재현·슬랙 수신(운영 수집을 멈춰야 함) — 배포 후 야간/마감 후 알림이 오지 않는지, 작업 중 멈춤 시 오는지 운영 관찰로 확인
- exe 빌드 후 제어판 실행 확인(배포 전)
