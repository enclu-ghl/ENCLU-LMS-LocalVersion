# AX-20261208-03 plan-check (Claude)

판정: **수용(보완 2건)**

- 코드 대조: `allocate` 결과 행의 `H`·`long`, `settings["hours"][mode]`·`break_min`·`short_eff_pct`로 계산 가능. `finish_estimate`는 `start + H/equiv + break`
  → 필요 단기를 직접 넣으면 목표 이하인지 테스트로 확인(지시서대로, allocate 재배분과 혼동하지 않음). `result[].target`(목표 환산 인원)과 이름이 겹치므로
  새 값은 `goal_time`·`required`로 둔다.
- 보완 1: 목표 시각 위젯 키를 근무 형태별(`mp_goal_normal`/`mp_goal_event`)로 둬서 근무를 바꾸면 그 형태의 종료 시각이 기본, 그날 바꾼 값은 형태별로 유지.
- 보완 2: 올림은 `ceil(x − 1e-9)`로 부동소수점 경계에서 1명 더 붙지 않게.
- 자정 넘김 근무는 범위 밖(지금 근무 형태 모두 낮 시간) — 목표 ≤ 시작+휴게면 오류.
- AppTest: 기존 방식(운영 DB `PGOPTIONS` 읽기 전용 + `ml.confirm_plan` 가짜 함수).
