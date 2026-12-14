# AX-20261214-01 plan-check (Claude, 2026-12-14)

지시서 `plan.md`를 실제 코드와 대조한 판정. 사용자는 "전부 진행 후 말해줘"라고 했으므로 6절 질문은 아래 기본값으로 정하고 결과 보고에 함께 알린다.

## 영향 파일 확인
| 지시서 항목 | 판정 | 근거 |
|---|---|---|
| `PLATFORMS`·`IMPLEMENTED_PLATFORMS`·`PLATFORM_SUPPORTED_MODES` (file_splitter_gui.py:90~116) | 수용 | 존재 확인. 새 플랫폼은 `[MODES[0]]`만 지원으로 등록 |
| `_normalize_cell_text`·`_parse_html_table_raw`·`read_wms_excel` (:560~644) | 수용(재사용 안 함) | `read_wms_excel`은 `pd.read_excel(dtype=str)`·`pd.read_csv` — 날짜 소수 초·NaN 처리로 값이 바뀔 수 있음. 새 모듈에서 별도 읽기 |
| `OrderTab.__init__`·`on_platform_change`·`on_mode_change` (:2135~2320) | 수용 | 모드 콤보 `self.mode_combo` 존재. 싱글 칸은 모드4~6에서만 보이는 `single_row` — 이 플랫폼은 모드1 고정이라 항상 숨김 → 별도 Spinbox 참조 불필요(지시서의 "참조 필요"는 수정) |
| `run_process`·`_run_process_worker` (:2343~) | 수용 | 기존 검사(파일·브랜드·폴더) 뒤 전용 경로로 분기, 기존 워커는 건드리지 않음 |
| `requirements.txt`·`ENCLU_SCM.spec` hiddenimports | 수용 | `xlwt` 추가. 새 모듈 `text_tidy`도 hiddenimports에 명시(pathex에 폴더가 있어 따라가지만 확실히) |
| 테스트 위치·방식 (tests/test_amazon_url_tab.py) | 수용 | `unittest`, `sys.path`에 폴더 추가, `DATABASE_URL=""` 방식 그대로 |

## 구현 결정 (지시서 "미확인" 부분)
- 새 모듈: `주문파일정리 프로그램/text_tidy.py` (읽기·변환·.xls 제한 검사·저장·재검증), 테스트: `tests/test_text_tidy.py`.
- 저장: 같은 폴더 임시 파일에 xlwt로 저장 → **xlrd로 다시 읽어 전 칸 비교** → 같을 때만 `os.replace`로 최종 경로 교체. 실패·잠김이면 임시 파일 삭제, 기존 파일 보존.
- 입력 파일과 결과 경로가 같으면 실행 거부.
- 덮어쓰기 확인은 `run_process`(Tk 메인 스레드)에서, 작업 스레드 시작 전에.

## 6절 질문 — 기본값으로 결정 (사용자에게 보고)
1. 수식 셀: **마지막 계산 결과(엑셀에서 보이는 값)** 를 쓴다. .xlsx에 계산 결과가 저장돼 있지 않으면 수식 문자열(`=...`)을 그대로 쓰고 로그에 경고. (.xls는 xlrd가 항상 계산 결과를 줌)
2. HTML 위장 파일: 기존과 같이 **첫 번째 표**만, 첫 행(제목)도 데이터로 포함. 표가 더 있으면 로그 경고. 칸 양끝 공백 제거는 HTML 표시 규칙이라 기존과 같게 유지. rowspan/colspan 펼치기는 안 함(WMS 파일에 없음).
3. 날짜 칸에 시각이 00:00:00: .xls는 값이 정수(시각 없음)면 `YYYY-MM-DD`, .xlsx는 표시 서식에 시·초가 없으면 `YYYY-MM-DD`, 있으면 `YYYY-MM-DD 00:00:00`.
4. 병합·서식만 있는 빈칸: **값만** 옮긴다(병합 해제, 병합 값은 왼쪽 위 칸). 끝쪽의 완전히 빈 행·열은 잘라 낸다(중간 빈 행·열은 유지).

## 지시서 수정 사항
- CSV: pandas 대신 `csv` 모듈로 읽어 빈 문자열·`NA` 같은 글자가 결측값으로 바뀌지 않게 함. 인코딩 순서는 기존과 같음(utf-8-sig → cp932 → shift_jis → euc-jp → cp949).
- 큐텐 싱글 칸 "잠금"은 별도 처리 불필요(모드1 고정 시 싱글 행 자체가 숨겨짐).
