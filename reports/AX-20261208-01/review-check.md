# AX-20261208-01 review-check (Claude)

## Codex 지적 1 (중간): UPH 표에서 고친 업체 건수가 모드 왕복 뒤 사라짐 — **수용, 수정함**
- 검증: Streamlit은 한 번의 실행에서 그려지지 않은 위젯의 상태를 지운다. 직접 입력 모드에서는 업체 표(`st.data_editor`)를 그리지 않으므로
  UPH로 돌아오면 표가 `t["by"]`(불러온 값)로 다시 만들어진다. `mp_delta`는 난이도 조정만 보관 → 지적이 맞다(이번 변경으로 생긴 회귀).
- 수정(app.py 인력 분배 블록):
  - 세션 `mp_cnt_edit`(`"동|업체"` → 건수)에 불러온 값과 다른 건수를 보관하고, 표 초기값으로 쓴다.
  - '남은 송장이 있는 업체만' 필터는 불러온 원래 건수 또는 보관 여부로 판단 → 0으로 고친 줄이 사라져 표 줄 위치가 밀리지 않게.
  - `mp_load_today`(물량 다시 불러오기)에서만 비운다 — 버튼 안내문("손으로 고친 건수는 되돌아가고")과 같은 동작.

## 실행한 테스트
- `py -B -m unittest tests.test_manpower_logic -v` — 27개 통과(신규 `BuildPlanManual` 6개 포함: 건수×wbar, UPH 경로와 결과 일치, 빠진 동·wbar 기본 1.0, 전체 0건 no_work, 기준 UPH 없음 오류, 잘못된 입력).
- AppTest(운영 DB, `PGOPTIONS=default_transaction_read_only=on`으로 쓰기 차단, 스크립트는 저장소 밖 임시 파일):
  - 기본 UPH, 직접 입력 전환 시 입력 0·다시 불러오기 비활성·물량 0이면 확정 잠금, 값 입력 후 계산 근거 표(예상 건수·평균 가중치·작업량) 정상, UPH 복귀 — 예외 0
  - 고친 업체 건수 보관값 주입 → 직접 입력 → UPH 왕복 뒤 값 유지 — 예외 0
  - `ml.confirm_plan`을 가짜 함수로 바꿔 확정 클릭: snapshot `source=manual`, `manual_counts`, `uph_loaded_at=None`, `vendors=[]`, 단기 합 = 입력 총원
## 실행하지 않은 테스트
- `tests/test_manpower_pg.py`(지시서대로 제외), 실제 확정 저장(운영 DB 쓰기), 데이터 편집기 직접 조작(AppTest 미지원 → 보관값 주입으로 대체), 브라우저 화면 확인
