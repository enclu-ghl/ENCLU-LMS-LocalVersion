## AX-20261203-01 review-check (Claude)

1차 검토는 메인 저장소 diff만 보고 "변경분 누락"을 지적했다 → 원인은 구현이 별도 저장소(`웹으로 진행 중인 건/`)에 있어서였다.
`-DiffRepo "웹으로 진행 중인 건"`으로 재검토 → **지적 사항 없음**. 수용.

Codex가 확인하지 못했다고 한 항목은 Claude가 실행했다:
- `py -m unittest tests.test_dong_gauge_staff` — 7개 통과 (미시작·진행중·중지/마감 0명·재시작·조회 실패 동·머리 합계·dong_staff 없을 때 기존과 동일)
- `py -m unittest discover -s tests` — 79개 통과(35개는 PG 시험이라 건너뜀), `py_compile app.py` 통과
- 서버 PC 운영 웹앱(localhost:8501) 전체 현황 화면 확인(읽기만): 일반·모니터 모드 모두 B동 7명·D동 8명·F동 5명, 머리 합계 20명 일치, 상태 '진행중', UPH 표시
- 실행 못 함: 휴식중·마감·미시작·조회 실패 상태의 실제 화면(그 시점 운영 데이터에 해당 동이 없어서 — 단위 시험으로만 확인), 좁은 화면(모바일) 표시

### 추가 수정 (화면 확인 중 발견한 기존 버그)
- 증상: 모니터 표시 모드가 재실행될 때(60초 자동 새로고침·화면 크기 변경) `CacheReplayClosureError: While running js_bridge()` 오류 화면.
- 원인: 2026-11-05 `c716d37`(Streamlit 1.64 대비 리팩터링)이 `js_bridge`를 `@st.cache_resource`와 `get_engine` 사이에 끼워 넣어,
  데코레이터가 `js_bridge`에 붙고 `get_engine`은 캐시가 풀렸다(매 호출 새 엔진·연결 풀).
- 조치: 데코레이터를 `get_engine`으로 되돌림. `tests/apptest_supply.py`는 `create_engine`을 같은 엔진을 돌려주는 함수로 바꾸므로 영향 없음.
- 확인: 컴파일·시험 79개 통과, 모바일 폭에서 모니터 모드 진입 후 재실행 2회 — 오류 없이 인원 카드 표시.
- 이 수정은 Codex 재검토를 받지 않았다(한 줄 원위치). 필요하면 `ax\codex-review.ps1 AX-20261203-01 -DiffRepo "웹으로 진행 중인 건"` 다시 실행.
