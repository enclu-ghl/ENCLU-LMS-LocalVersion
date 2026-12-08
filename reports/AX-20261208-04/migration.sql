-- AX-20261208-04 웹앱 접속 코드 계정·권한 표 4개 (적용 전 전체 pg_dump + 사용자 승인 필요)
-- 기존 표는 바꾸지 않는다. 되돌리기: DROP TABLE auth_audit, auth_login_fail, auth_device, auth_account;
-- 코드·토큰 원문은 어디에도 저장하지 않는다(HMAC 값만, 비밀값은 웹 .env WEB_AUTH_SECRET).
-- 적용: psql -f (UTF-8 파일 그대로)
BEGIN;

-- ① 직원 계정. cards/perms는 auth_logic.CARDS / ADMIN_PERMS의 키만.
CREATE TABLE public.auth_account (
    id             bigserial PRIMARY KEY,
    name           text NOT NULL CHECK (btrim(name) <> ''),
    code_digest    text NOT NULL UNIQUE,
    is_active      boolean NOT NULL DEFAULT true,
    cards          text[] NOT NULL DEFAULT '{}',
    perms          text[] NOT NULL DEFAULT '{}',
    created_at     timestamptz NOT NULL DEFAULT now(),
    code_issued_at timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    last_seen_at   timestamptz
);
-- 같은 이름의 사용 중 계정은 하나만(공백·대소문자 무시)
CREATE UNIQUE INDEX auth_account_active_name_uq ON public.auth_account (lower(btrim(name))) WHERE is_active;

-- ② 기억된 기기(브라우저 쿠키 토큰). account_id NULL = 마스터.
CREATE TABLE public.auth_device (
    id           bigserial PRIMARY KEY,
    account_id   bigint REFERENCES public.auth_account(id) ON DELETE CASCADE,
    token_digest text NOT NULL UNIQUE,
    master_fp    text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    revoked_at   timestamptz,
    last_seen_at timestamptz,
    user_agent   text NOT NULL DEFAULT '',
    CHECK ((account_id IS NULL) = (master_fp IS NOT NULL))
);
CREATE INDEX auth_device_account_idx ON public.auth_device (account_id) WHERE revoked_at IS NULL;

-- ③ 코드 입력 실패(연속 실패 제한용). 코드 원문은 남기지 않는다.
CREATE TABLE public.auth_login_fail (
    id bigserial PRIMARY KEY,
    ip text NOT NULL DEFAULT '',
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX auth_login_fail_ip_at_idx ON public.auth_login_fail (ip, at DESC);

-- ④ 계정·권한 변경 이력. 변경과 같은 트랜잭션으로 쓴다. detail에 코드·토큰은 넣지 않는다.
CREATE TABLE public.auth_audit (
    id         bigserial PRIMARY KEY,
    at         timestamptz NOT NULL DEFAULT now(),
    actor      text NOT NULL CHECK (btrim(actor) <> ''),
    action     text NOT NULL CHECK (btrim(action) <> ''),
    account_id bigint,
    detail     jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX auth_audit_at_idx ON public.auth_audit (at DESC);

COMMIT;
