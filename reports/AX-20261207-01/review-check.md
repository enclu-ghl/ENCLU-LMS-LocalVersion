# AX-20261207-01 review-check (Claude)

| Codex 지적 | 판정 | 조치 |
|---|---|---|
| 1. `--force` 재발송이 명확히 실패하면 기존 sent/unknown 기록까지 지워 다음 자동 실행이 중복 발송 | **수용** (코드로 재현되는 경로) | 실패 시 이번 실행 전 기록으로 복원. 회귀 테스트 `test_force_failure_keeps_previous_record`(sent·unknown 둘 다) |
| 2. HTTP 5xx·연결 후 끊김을 '확실한 실패'로 분류해 자동 재발송 가능 | **수용** | 확실한 실패 = HTTP 4xx, 주소 못 찾음(gaierror), 연결 거부만. 5xx·연결 재설정·시간 초과·이상 응답은 unknown. 테스트 `test_server_error_and_reset_are_unknown` |

재실행: `py -B -m unittest tests.test_weekly_slack_notice tests.test_weekly_logic` → 30개 중 21개 통과·9개 건너뜀(기존 DB 시험, WEEKLY_PG_TEST 미설정), 실패 0.
