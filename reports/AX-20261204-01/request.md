## AX-20261204-01 출고 요약(sku_daily_shipment) 빈 날 방지

AX-20261203-02 plan-check 4절에서 발견, 사용자 승인(2026-12-04) 후 진행. 작은 수정이라 Codex 지시서 없이 Claude가 구현하고 Codex 검토만 받는다.

- 증상: 요약이 11-27 18:17 이후 갱신 안 됨. 서버 `UPH 시스템/.env`의 `UPH_SKU_AGG_INTERVAL_SEC=604800`(7일) > 재계산 범위 3일 → watchdog 재시작 직후에만 돌았다.
- 조치
  1. 서버 `.env` 값 3600으로 복구(커밋 대상 아님).
  2. `watchdog_agent.py`: `sku_agg_start(today, last_done)` — 요약 테이블의 마지막 날짜가 오래됐으면 그 날짜 −3일부터 재계산(상한 45일, 원본 보존 2개월 안쪽). `sku_agg_last_done(engine)` = `MAX(work_date)`.
  3. 운영 DB 보충: 11-24~12-04 `build_sku_daily_shipment`(멱등 upsert) 실행. 백업 `_local_db/backups/sku_daily_shipment_backup_20261204_153406.csv`(4,009행).
- 시험: `tests/test_watchdog_sku_agg_start.py` 4개 신규, 기존 재시도 시험에 `sku_agg_last_done` 가짜 추가. `UPH 시스템/tests` 103개 통과.
- 보충 결과(일별 출고량 = 원본 일치): 11-24~27 변화 없음, 11-28 10,029 · 11-29 1,970 · 11-30 26,675 · 12-01 13,906 · 12-02 23,436 · 12-03 21,272 · 12-04 13,059(진행 중).
- 남은 것: 운영 watchdog 재시작(새 코드·설정 반영) — UPH 제어판에서 사용자.
