# AX-20261208-04 plan-check (Claude)

## 판정: 수용 (일부 구체화·수정)

## 실제 확인한 것
- Streamlit 1.64: `st.context.cookies`, `st.context.ip_address`, `st.context.headers` 있음(`runtime/context.py`).
  쿠키는 웹소켓 연결 시점 요청 헤더에서 읽힌다 → 로그인 직후 같은 세션에서는 쿠키가 안 보이므로 세션 상태로 인증을 이어 가고, 새로고침·새 탭부터 쿠키로 복원.
- `st.iframe(html)`은 srcdoc로 들어가고, 기존 `js_bridge` 스크립트가 `window.parent.document`에 접근해 동작 중(app.py 3300·5417줄) → 부모 문서 쿠키 쓰기·지우기 가능.
  `HttpOnly` 불가는 지시서 지적대로 전제하지 않는다. 사내망·Tailscale HTTP 접속이라 `Secure`도 붙이지 않음(`SameSite=Lax`, `path=/`).
- 시스템 분기: `_SYSTEM_KEYS`·`active_system`(app.py 2500·2573~2582), 메뉴 `_nav_radio`(2557), 허브 카드 `hub_apps`(2655).
  '🗄️ 로그 보관 및 정리'는 dbadmin 카드 메뉴(2807) → 마스터 전용(요청서와 일치).
- 운영 웹앱은 `웹으로 진행 중인 건/app.py`를 직접 실행 → 저장 즉시 운영 반영. 기존 관례대로 **작업 사본(scratchpad/webdev) + 포트 8502**에서 개발하고 검증 후 운영 폴더로 옮긴다.
- 웹 `.env`는 `.gitignore`(`*.env`) 대상. `WEB_MASTER_CODE`는 UPH `.env` 값을 복사해 넣음(값 비교로 사용자 지정 코드와 일치 확인, 출력 안 함).

## 수정·구체화
1. **코드·토큰 저장:** 서버 비밀값 `WEB_AUTH_SECRET`(웹 `.env`, 무작위 생성, 저장소 밖)로 HMAC-SHA256.
   - 직원 코드: `code_digest = HMAC(secret, "code:"+코드)` UNIQUE → 조회·충돌 방지(마스터 코드와도 비교). DB만 유출돼선 6자리 대입 불가.
   - 기기 토큰: `secrets.token_urlsafe(32)`, DB엔 `HMAC(secret,"tok:"+토큰)`만.
   - 마스터 코드 변경 감지: 마스터 기기 행에 `master_fp = HMAC(secret,"master:"+마스터코드)[:16]` 저장, 매 실행 현재 값과 비교.
   - `WEB_AUTH_SECRET`이 바뀌면 모든 코드·기기가 무효(재발급 필요) — 운영 문서에 명시. 마스터 코드나 비밀값이 비어 있으면 로그인 강제 시 접속 불가(열어 두지 않음).
2. **연속 실패 제한:** DB 표 `auth_login_fail(ip, at)`. 같은 IP 10분 안 5회 실패 → 10분 대기 안내. 프로세스 재시작·여러 세션으로 우회 안 됨. 코드 원문은 남기지 않음.
3. **이력:** `data_change_history`는 대상 표 CHECK 제약이 있어 손대지 않고 새 표 `auth_audit`(actor, action, account_id, detail JSON — 코드·토큰 제외)을 쓴다. 계정 변경과 같은 트랜잭션.
4. **표(새 4개):** `auth_account`(이름·code_digest UNIQUE·사용 여부·cards text[]·perms text[]·발급/접속 시각),
   `auth_device`(account_id NULL=마스터, token_digest UNIQUE, master_fp, 만료·폐기·마지막 사용), `auth_login_fail`, `auth_audit`. 마지막 접속 갱신은 5분에 한 번으로 제한(매 실행 쓰기 방지).
5. **이행 순서(질문 2 답 — 직원 접속 중단 없음):** `.env` `WEB_LOGIN_REQUIRED`(기본 0).
   0이면 지금처럼 누구나 전체 사용 + 사이드바 '로그인' 버튼(마스터가 들어가 직원 코드 발급). 표 적용(승인) → 직원 코드 배포 → 1로 바꿔 강제.
   1인데 표가 없으면 마스터 코드만 허용(직원 안내), DB 연결 오류면 전원 차단·오류 안내(우회 금지).
6. **권한 검사:** `auth_logic` 순수 함수(`effective_cards`, `can_card`, `can_admin`)로 판정. app.py는 허브 카드·사이드바 목록을 거르고, 시스템·메뉴 분기 전에 `active_system`/`menu`를 재검사(주소·세션 값 불신).
   제한 동작(재고 전체 초기화·피킹존 전체 교체·인력 분배 설정 저장)은 **버튼 잠금 + 쓰기 직전 재확인** 둘 다. F13 확인 체크는 유지.
7. **작성자 기본값(질문 1):** 수정 가능한 초기값으로 채움(수용). 계정 이력의 실행 주체는 인증 계정으로 고정.
8. **공용 PC(질문 3):** 기기용 직원 계정 + 30일(수용). 연장은 후속.
9. `wp_member` 연결은 제외(수용).

## 시험 계획
- 단위: `tests/test_auth_logic.py` — 권한 조합·기본값·마스터 전용·코드 생성(혼동 문자 제외)·HMAC·토큰 만료/폐기/마스터 변경·실패 제한 판정·이력에 비밀값 없음.
- PG: `tests/test_auth_pg.py` — TEMP 표로 발급 충돌(UNIQUE)·재발급/중지 시 토큰 폐기·권한 변경+이력 원자성·롤백. 운영 표 무변경.
- AppTest(읽기 전용 세션, 인증 저장소는 가짜로 대체): 미로그인 차단·직원 권한별 카드/메뉴·주소 직접 접근 차단·마스터 카드·표 없음/DB 오류.
- 브라우저(8502 사본): 표 적용 승인 후 실제 로그인·새로고침·로그아웃·재발급·중지. 운영 표에 시험 계정을 만들게 되므로 승인 범위에 포함해 요청.
