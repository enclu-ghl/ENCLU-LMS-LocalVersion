# AX-20261207-05 review-check (Claude)

| Codex 지적 | 판정 | 근거 | 조치 |
|---|---|---|---|
| 1. 포기한 조각이 다음 주기에 상대 날짜로 다시 계산돼 그 실제 날짜가 영구 누락 | **수용** | 조각이 `start/end` 오프셋만 들고 있었음 — 12-07의 -21~-19(11-16~18)를 포기하면 12-11 주기 범위(11-20~)에서 빠짐 | 주기를 채울 때 조각을 실제 날짜(`d1`,`d2`)로 고정, 조회 때 `ReconQueue.offsets()`로 그날 기준 오프셋 변환. 포기 조각은 `carry`로 다음 주기 맨 앞에 같은 날짜로 다시 넣음(새 범위에 포함되면 생략, 60일보다 오래되면 경고 후 버림). 시험 `test_given_up_chunk_retried_next_cycle_with_same_dates`, `test_chunks_fixed_to_real_dates`, `test_too_old_carry_dropped` |
| 2. 재확인이 페이지·팝업 오류로 실패해도 새로고침이 예약되지 않음 | **수용** | `run_download_macro`는 다운로드 창을 못 얻어도 `False` — 시간 초과와 구분 안 됨 | `LAST_DOWNLOAD_TIMED_OUT` 표시(폴링 상한 초과 때만 True, 매 조회 시작 때 초기화). 재확인 실패가 시간 초과가 아니면 `record_round(False)`로 다음 회차 전 새로고침. 시험 `test_recon_page_error_schedules_refresh_but_timeout_does_not` |

## 실행한 시험
- `py -B -m unittest discover -s "UPH 시스템/tests"` — 115개 통과

## 실행하지 않은 시험
- 실제 WMS에서 3일 조각 조회 시간(매크로 재시작 후 로그로 확인 예정)
- 실제 팝업 실패 상황에서의 새로고침
