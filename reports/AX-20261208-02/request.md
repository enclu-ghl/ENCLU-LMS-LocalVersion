# AX-20261208-02 주문파일정리(파일 찢기) — 아마존 URL 관리 탭 개선

대상: `주문파일정리 프로그램/file_splitter_gui.py` `AmazonUrlTab` (루트 저장소, 허브에서 실행되는 tkinter 프로그램). DB 표 `fs_amazon_url_map(hscode, asin, url)`.

## 사용자 요청 (2026-12-08)
1. '➕ 추가'를 눌러도 됐는지 애매함 → 완료 팝업 필요. (수정·삭제도 같은 기준이 자연스러움)
2. 목록에서 다른 코드를 클릭한 뒤 새 코드를 등록하려 하면 그 선택에서 벗어날 수 없음.
3. URL은 공통 앞부분 + 맨 뒤 ASIN 구조라, 등록 시 자동 반영해 주면 편하지 않을지 검토.

## Claude 사전 조사
- 2번 원인 추정: `_poll`(POLL_INTERVAL_MS마다) → `_refresh_tree`가 선택된 HSCODE를 다시 `selection_set` 한다. unbind/bind로 막으려 했지만
  `<<TreeviewSelect>>`는 가상 이벤트라 큐에 쌓였다가 bind 복구 뒤 발생 → `on_select`가 입력칸을 선택된 행 값으로 덮어씀.
  선택 해제 수단(버튼·빈 곳 클릭·Esc)도 없음. 추가 후에도 선택이 남는다.
- 3번 DB 실측(읽기 전용): 317건 중 308건이 `https://www.amazon.co.jp/dp/` + ASIN(304) 또는 `amazon.co.jp/dp/` + ASIN(4).
  나머지 9건 중 6건은 같은 ASIN 뒤에 다른 문자가 붙은 형태, 3건은 URL 속 ASIN이 ASIN 칸과 다름(데이터 확인 필요 — 이번 작업에서 자동 수정하지 않음).
  아마존 정리 매칭(`clean_amazon`)은 HSCODE로 URL 칸을 그대로 씀.

## 제안
- 1: 추가·수정·삭제 성공 시 `messagebox.showinfo`(무엇을 했는지 HSCODE 포함).
- 2: `on_select`는 사용자가 실제로 다른 행을 고를 때만 입력칸을 채움(폴링 재선택은 무시). '새로 입력(선택 해제)' 버튼 + Esc/빈 곳 클릭으로 선택 해제·입력칸 비우기. 추가 성공 후 선택 해제·입력칸 비움.
- 3: ASIN 입력 시 URL 칸을 `https://www.amazon.co.jp/dp/<ASIN>`으로 자동 채움(사용자가 URL을 직접 다른 값으로 고친 경우는 덮어쓰지 않음). URL만 붙여 넣으면 `/dp/<10자리>`에서 ASIN을 뽑아 ASIN 칸 자동 채움. 엑셀 일괄 추가도 URL이 비고 ASIN이 있으면 같은 규칙으로 채움. ASIN 형식(영문 대문자·숫자 10자리) 경고. 순수 함수로 빼서 단위 테스트.
- 기존 데이터 일괄 변경 없음, DB 스키마 변경 없음.

## 제약
- 운영 DB 시험 쓰기 금지(사용자 승인 필요). GUI는 단위 테스트(순수 함수) + 가능하면 tkinter 위젯 생성 시험(DB 함수 모의)으로.
- 업체명·실제 ASIN을 문서에 쓰지 말 것.
