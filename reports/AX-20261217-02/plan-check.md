# AX-20261217-02 plan-check (Claude, 2026-12-17)

지시서 `plan.md`(Codex)를 웹앱 코드와 운영 DB(읽기 전용 조회)로 대조한 판정. **종합: 수용(일부 수정)** — 권한 설계 방향·쓰기 직전 재확인·
우회 경로 지적이 맞다. 6절 질문 5개는 아래 추천안을 사용자에게 확인받는다.

## 1. 사실 확인
| 지시서 항목 | 판정 | 근거 |
|---|---|---|
| `Principal.can_admin`이 `open`도 통과 | 맞음 | auth_logic.py:92~96. 운영은 `WEB_LOGIN_REQUIRED=1`이라 `open` 없음, 개발 사본(8502)만 `open` |
| 임시 공용 코드 = 마스터 종류 | 맞음(코드), **운영엔 없음** | 서버 웹 `.env`에 `WEB_TEMP_MASTER_CODE` 줄 없음(12-14 삭제). 코드 경로만 남음 |
| `update_task`도 우선순위를 바꿈 → 정리 화면만 막으면 우회 | 맞음 | weekly_logic.py:223~250 `priority` 갱신 |
| 삭제 경로 `delete_task`·`delete_item`, 정리 `update_priorities` | 맞음 | weekly_logic.py:256·316·330 |
| `wp_write`가 쓰기 직전 토큰 재해석 | 맞음 | app.py:9523~9535(직원만, 카드·보기전용 재확인) |
| `wp_pick_owner` 이름 대조 | 맞음 | app.py:9556 |
| `weekly_admin`으로 팀장 지정 가능 → 권한 상승 | **맞음, 실제 위험** | 활성 계정 9개 중 `weekly_admin` 6개(개인 전원). 팀원 관리 화면에서 `is_leader` 변경 가능 |
| 출고 외 작업 재집계 보존 | 맞음 | daily_agg_logic upsert가 두 칸을 안 건드리고, 원천 소멸 삭제도 표시 행 제외 |

## 2. DB 실측 (읽기 전용)
- `auth_account` 9개(활성 9): 개인 6 + 현장 PC 3. `wp_member` 6명(활성 6, 팀장 1), `name` UNIQUE.
- 이름 대조: 개인 계정 6개 ↔ 팀원 6명 **정확히 1:1**, 팀원 중 계정 없는 사람 0, 현장 PC 3개는 팀원 없음. 팀장 계정은 weekly 카드·weekly_admin 보유.
- 주간 계획 사용 기록: 할일 9건 모두 작성 때 우선순위 지정(팀장 아닌 사람 5건), '우선순위 변경'은 팀장만 4회, 삭제는 아직 0회.
- `wp_member`에 계정 연결 칸 없음 → `account_id bigint NULL REFERENCES auth_account(id)` + 부분 유일 인덱스(NULL 제외) 추가가 맞다.

## 3. 수정 사항
1. **연결 이전은 이름 1:1 후보를 화면(채팅)에 보여 주고 사용자 확인 후 적용** — 지시서의 "자동 확정 금지"는 유지하되, 6쌍이 모두 정확·유일하므로
   별도 대응표 파일 없이 일회성 스크립트가 후보를 출력 → 사용자 "확인" → 같은 스크립트가 id로 적용. 실명은 저장소에 남기지 않음.
2. 팀장 판정 함수는 `auth_logic`이 아니라 **주간 계획 명단을 아는 쪽**(`weekly_logic.is_leader_account(cur, account_id)` + `auth_logic`의 공통 래퍼 `require_leader`)으로 둔다 — auth 모듈이 wp 표를 직접 알지 않게.
3. 임시 공용 코드는 `Principal`에 `is_temp` 표시를 더해 팀장 전용 기능에서 차단(운영엔 없지만 코드 경로가 남아 있으므로).
4. 출고 외 작업 저장 때 집계 행이 없으면 **먼저 그날 `rebuild_date`를 돌리고**, 그래도 없으면(그 동이 출고·인원 기록 없이 출고 외 작업만 한 날)
   빈 집계 행(원천 값 NULL, `source_intact=false`)을 만들어 표시를 저장한다 — 이 행은 재집계 삭제 조건(표시 있음 제외)으로 보존된다. 동은 현재 B·D·F동 + 그날 집계에 있는 동.
5. 동시성은 저장 트랜잭션에서 계정·팀원 행을 `FOR SHARE`로 읽는 정도로 충분(팀장 해제·계정 중지 쪽은 `FOR UPDATE`) — 별도 잠금 순서 설계는 과함.
6. 적용 순서에서 "Codex 검토"는 운영 적용 **전**으로 옮긴다(이번 AX-20261217-01과 같은 순서).

## 4. 6절 질문 — 추천안 (사용자 확인 필요)
1. 임시 공용 코드: 팀장 전용 기능에서 **차단**(실제 마스터만 예외). 지금 운영엔 임시 코드가 없어 영향 없음.
2. 주간 계획: **작성 때 우선순위 지정은 누구나**(지금 팀원 5건이 그렇게 씀), **이미 있는 할일의 우선순위 변경은 팀장만**(정리 화면·수정 화면 둘 다).
   **할일 삭제는 팀장 + 작성한 본인**(오타 할일을 본인이 지울 수 있게), **체크 항목 삭제는 누구나**(내용 편집에 가까움).
3. `weekly_admin`은 팀원 추가·사용 중지에 유지, **팀장 지정·해제와 계정 연결은 마스터만** — 지금 개인 6명 모두 weekly_admin이라 이대로면 누구나 자신을 팀장으로 만들 수 있음.
4. 집계 행이 없으면 막지 말고 3절 4번처럼 처리(먼저 재집계, 없으면 빈 행 생성). 과거 동(A동 등)은 그날 집계에 있으면 수정 가능.
5. '없음'으로 바꿔도 메모는 유지(메모가 근거). 계정·팀원 재활성 시 연결과 팀장 표시는 그대로 다시 유효.

## 5. 그대로 수용
- 시험 11개 이름·기대값, 기존 웹 시험 + AppTest auth·actor 통과 조건.
- 마이그레이션 분리·pg_dump·사용자 승인, `app.py` 외 모듈 변경 → 웹앱 재시작, 롤백(코드 되돌리기 → 재시작 → 필요 시 칸 제거).
- 계수 승인은 판정 함수와 시험만, 화면 없음.

## 6. 실행하지 않은 것 (계획 검증 시점)
- 운영 DB 쓰기 없음(SELECT만). 구현·시험은 사용자 질문 확정 후.

## 7. 구현 기록 (2026-12-17, 사용자 "추천대로 구현 진행" — 4절 추천안 1~6 그대로)
**웹 저장소(ENCLU-LMS)**
- `auth_logic.py`: `LEADER_ACTIONS`(5종: 우선순위 변경·남의 할일 삭제·출고 외 작업·계수 승인·계수 되돌리기), `is_real_master`(임시 공용 제외),
  `leader_link_ready`, `is_leader(cur, p, lock)`(id 연결 + 계정 사용 중 + 팀원 사용 중 + 팀장 표시, lock이면 `FOR SHARE OF m, a`),
  `require_leader(cur, p, action)`. `weekly_admin` 이름을 "팀원 관리 (추가·사용 중지)"로.
- `weekly_logic.py`: `_has_link`(마이그레이션 전 DB 호환), `list_members`에 account_id, `add_member(..., can_set_leader, account_id)`,
  `update_member(..., can_set_leader)`, 새 `link_account`, `update_task(..., leader)`(잠근 DB 값과 우선순위가 다르면 거부),
  `delete_task(..., leader)`(본인 작성만), `update_priorities(..., leader)`. 체크 항목 삭제는 그대로 누구나.
- `daily_agg_logic.py`: `list_non_shipping`, `save_non_shipping`(오늘·미래 거부, 300자, 행 없으면 재집계 → 그래도 없으면 빈 행, 바뀐 때만 이력).
- `correction_logic.py`: 이력 대상 표에 `mp_daily_dong`.
- `app.py`: `wp_write(role=)`가 저장 트랜잭션 안에서 토큰 재해석 후 팀장/마스터 판정, 우선순위 정리 메뉴는 팀장만(`_LEADER_MENUS`),
  수정 화면 우선순위 잠금, 삭제는 팀장·본인만, 팀원 관리의 팀장 칸은 실제 마스터만, 계정 관리에 팀원 연결/해제(실제 마스터만),
  인력 분배에 '출고 외 작업' 탭(입력은 팀장, 보기는 누구나, 변경 이력). 
  **덤으로 찾은 버그:** 인력 분배 화면의 지역 변수 `al = plan["alloc"]`이 권한 모듈 `al`을 덮어써 같은 실행 안에서 권한 함수가 죽음 → `mp_alloc`으로 이름 변경.
- 시험: 새 `tests/test_leader_pg.py` 11개, `tests/apptest_actor.py`에 연결·잠금·메뉴·출고 외 작업 화면 확인 추가.

**메인 저장소:** `reports/AX-20261217-02/migration.sql` — `wp_member.account_id`(NULL 허용 FK, ON DELETE SET NULL) + 부분 유일 인덱스,
`data_change_history` 표 목록 CHECK에 `mp_daily_dong` 추가. 실제 연결값은 넣지 않음.

**실행한 시험**
- 웹 전체 unittest(PG 플래그 7개 켬): 263개 통과(기존 252 + 새 11), 건너뜀 0.
- AppTest actor: 실패 0(새 확인 포함 — 명단 추가 시 id 연결, 이름만 같으면 미연결, 연결/해제 버튼, 직원 우선순위 잠금·메뉴 숨김,
  팀장 메뉴·우선순위 가능, 출고 외 작업 입력칸 팀장만, 연결 끊으면 즉시 권한 없음). AppTest auth: 47건 OK, 실패 0.
- `app.py` 컴파일 확인.

**실행하지 못한 것**
- 두 연결 동시 경합 시험(`test_concurrent_role_revocation_and_save`): TEMP 표는 다른 연결에서 안 보여 이 방식으로는 불가 — `FOR SHARE`(저장) ↔ `FOR UPDATE`(팀장 해제·계정 중지) 잠금으로 직렬화되는 구조만 확인.
- 출고 외 작업 '저장' 버튼 화면 클릭(AppTest 세션이 읽기 전용이라 운영 표에 못 씀) — 저장 로직은 PG 시험 3개로 확인.
- 운영 적용(백업·마이그레이션·연결·재시작) — 사용자 승인 대기.

## 8. 운영 적용 기록 (2026-12-17, 사용자 "운영 적용 진행")
- 백업: `BACKUP_DIR/pre_AX-20261217-02_20261217_1624.sql.gz` (39.9MB, COPY 표 48개, 주요 표 누락 없음, 정상 종료 표시 확인)
- 마이그레이션: `wp_member.account_id` bigint NULL + FK `wp_member_account_id_fkey` + 부분 유일 인덱스 `wp_member_account_id_key`,
  `data_change_history_table_name_check`에 `mp_daily_dong` 포함 확인.
- 연결: 같은 이름 활성 계정 ↔ 팀원 6쌍을 한 트랜잭션으로 `link_account`(활동 기록 작성자 "관리자 일괄 연결(AX-20261217-02)").
  적용 전 검사(후보 정확히 6쌍, 계정 이름 중복 0) → 적용 후 검사(id 연결 6 = 이름 일치 6, 미연결 팀원 0, 미연결 계정 3 = 현장 PC, 유효 팀장 1) 통과 후 커밋.
- 되돌리기 순서: 웹 코드 되돌리기 → 웹앱 재시작 → `ALTER TABLE public.wp_member DROP COLUMN account_id;`
  → (mp_daily_dong 이력이 없을 때만) CHECK 원복. 전체 복원은 위 백업(이후 데이터 유실 주의).