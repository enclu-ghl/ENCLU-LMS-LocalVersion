# AX-20261208-01 plan-check (Claude)

판정: **수용(보완 3건)**

## 코드 대조
- `build_plan`(manpower_logic.py:250) 반환 `{"vendors","alloc","finish"}`, `allocate`·`finish_estimate`는 동 단위 workload만 받음 → 동 건수 × `wbar`를 넘기는 순수 함수로 충분. 확인함.
- `mp_std[d]["wbar"]`는 `dong_avg_weight`(실적 없으면 1.0) — app.py 6646~6650. 확인함.
- 기준 UPH가 없으면 `allocate`가 양수 작업량에 `MpError` → 직접 입력에서도 그대로 오류 표시. 확인함.
- 확정 기록은 `recent_plans` → snapshot의 `result`만 읽음(app.py 6973). `source` 없는 옛 기록 구분 필요 — 지시서와 같음.
- 지시서 줄 번호는 실제보다 수십 줄 앞섬(내용 위치는 맞음). AppTest 전용 파일이 없다는 지적도 맞음.

## 보완
1. `confirm_plan`의 활동 기록(`배치 확정` detail)에도 `source`를 넣어 '변경 기록' 풀이에 "직접 입력" 표시 — 지시서에 없음, 같은 목적.
2. 직접 입력 화면에는 UPH 불러온 잔여를 **참고 문구**로만 함께 보인다(입력값은 0부터, 미리 채우지 않음). 덜 들어온 숫자와 비교해 넣기 쉽게.
3. 직접 입력 칸은 별도 세션 키(`mp_man_B` 등)를 쓰고, 업체 조정 표는 그 모드에서 그리지 않아 `mp_delta`가 바뀌지 않게 한다(전환 왕복 시 서로 안 섞임).

## 테스트 계획
- 실행: `py -B -m unittest tests.test_manpower_logic -v` (합성 데이터, DB 없음)
- AppTest: 운영 DB 읽기만 하는 화면 렌더링(모드 전환, 결과 카드) — 확정 클릭 안 함
- 미실행 예정: `tests/test_manpower_pg.py`(지시서대로), 실제 확정 저장
