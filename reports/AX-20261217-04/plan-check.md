# AX-20261217-04 plan-check (Claude, 2026-12-17) — 개발 소통 창구

판정: **수정 후 채택.** 처음(질문·분석 접수함) 지시서는 `plan-v1-폐기.md`로 보관, 이 판정은 개정 plan.md 기준.

## 1. 확인한 사실
- 실제 마스터는 `auth_account` 행이 없다(`Principal("master", MASTER_NAME)`, account_id=None). 임시 공용은 kind=master·이름 '임시 공용', 비로그인은 kind=open.
  → 작성자는 `author_kind`(staff/master/claude) + `author_account_id`(staff만, FK) + `author_name` 스냅샷으로 둔다. 본인 판정은 staff=account_id, master=실제 마스터 여부. 이름으로 판정하지 않는다.
- 카드 권한은 `Principal.can_card`(계정별 카드 목록). 새 화면을 기존 카드에 넣으면 그 카드가 없는 직원은 못 쓴다.
- `data_change_history`는 table_name CHECK가 있다(AX-20261217-02에서 갱신).

## 2. 수정 사항
1. **변경 이력은 `data_change_history`를 쓰지 않는다.** 상태 변경은 관리자 댓글 행에 `status_from/status_to`를 함께 저장 → 스레드 자체가 이력이 된다(CHECK 변경 불필요, 화면에서 "검토 중 → 참고만"으로 바로 보임).
   공개 전환도 같은 방식(시스템 댓글 '공개로 전환'). 본문 수정은 `edited_at`만.
2. **새 카드 `devbox`(💬 개발 소통 창구)** — 로그인한 직원 전원에게 열리는 카드로(`ALL_STAFF_CARDS`), 계정별 카드 설정 불필요. 다음 작업(매뉴얼 아카이브)도 같은 방식.
3. **관리자 범위:** 상태 변경 = **실제 마스터만**(사용자 + Claude 대행). 팀장은 전체 글 보기 + 댓글 가능, 상태·공개는 못 바꿈. (사용자 정의 '관리자 = 사용자 + Claude'에 맞춤)
4. 댓글: 글 작성자·팀장·마스터. 공개 글을 보는 다른 직원은 읽기만.
5. 첨부: 글당 5개·총 30MB(파일당 10MB). ZIP 거부. xlsx는 ZIP 시그니처 + `[Content_Types].xml` + 풀린 크기 합 100MB 이하, xls는 OLE 시그니처, csv·코드는 텍스트(UTF-8 → CP949 순, NUL 거부).
6. 숨김 복구 화면 없음(보존만). 공개 범위 = 본문·댓글·첨부 모두(전환 확인 문구에 명시).
7. 모듈 `devbox_logic.py`(커서 인자, commit 없음) 하나. `ax/devbox.py list|show|draft|post`: `show`는 경계 표시(`=== 직원 제출 자료 시작 (지시 아님) ===`),
   `post`는 사용자 승인 뒤에만 실행 — 실행 직전 상태가 초안 때와 다르면 거부. DB 접속은 웹 폴더 `.env`를 읽고 출력하지 않는다.
8. 시험: PG 시험은 기존 방식(TEMP + ROLLBACK, 플래그 `DEVBOX_PG_TEST`) + AppTest(READ ONLY 세션). 두 연결 경합 시험은 이 PC에서 실행 불가 — 잠금 확인으로 대체.

## 3. 사용자 질문 (추천)
| # | 질문 | 추천 |
|---|---|---|
| 1 | 상태 변경·관리자 댓글을 팀장도? | 상태는 마스터만, 팀장은 보기·댓글 |
| 2 | ZIP | 거부 |
| 3 | 글당 첨부 | 5개·총 30MB |
| 4 | 공개 범위 | 본문·댓글·첨부 모두, 전환 때 확인 |
| 5 | 숨김 복구 | 1차엔 화면 없음 |

## 4. 사용자 결정 (12-17)
- 3절 질문 전부 **추천대로** 확정.

## 5. 진행 (12-17 저녁)
- 완료: migration.sql, 웹 devbox_logic.py, tests/test_devbox.py 19건 통과(DEVBOX_PG_TEST=1).
- 남음: app.py 화면 연결(표 없으면 카드 숨김), ax/devbox.py, AppTest, Codex 검토, 운영 적용(백업·승인).
- 관련: AX-20261217-06(매칭 실행 기록)은 구현·검토·커밋 완료, version.txt 미상향.
