-- AX-20261217-04 개발 소통 창구 — 새 표 3개 (기존 표 변경 없음)
-- 적용 전 pg_dump 백업, 사용자 승인 후 적용.
-- 되돌리기(글·첨부도 사라지므로 먼저 백업):
--   DROP TABLE public.devbox_attachment, public.devbox_comment, public.devbox_post;
BEGIN;

CREATE TABLE public.devbox_post (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    author_kind        text NOT NULL CHECK (author_kind IN ('staff', 'master')),
    author_account_id  bigint REFERENCES public.auth_account(id),
    author_name        text NOT NULL CHECK (btrim(author_name) <> ''),
    kind               text NOT NULL CHECK (kind IN ('기능 제안', '직접 만든 코드·프로그램', '시스템 개선', '데이터 질문')),
    title              text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    body               text NOT NULL CHECK (char_length(btrim(body)) BETWEEN 1 AND 20000),
    status             text NOT NULL DEFAULT '접수'
                       CHECK (status IN ('접수', '검토 중', '반영 예정', '반영 완료', '수정 요청', '참고만')),
    is_public          boolean NOT NULL DEFAULT false,
    created_at         timestamptz NOT NULL DEFAULT now(),
    edited_at          timestamptz,
    hidden_at          timestamptz,
    hidden_by          text,
    CHECK ((author_kind = 'staff') = (author_account_id IS NOT NULL))
);
CREATE INDEX devbox_post_created_idx ON public.devbox_post (created_at DESC);
CREATE INDEX devbox_post_author_idx ON public.devbox_post (author_account_id, created_at DESC);

CREATE TABLE public.devbox_attachment (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    post_id     bigint NOT NULL REFERENCES public.devbox_post(id) ON DELETE CASCADE,
    filename    text NOT NULL CHECK (btrim(filename) <> '' AND char_length(filename) <= 150),
    ext         text NOT NULL,
    size_bytes  integer NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 10485760),
    content     bytea NOT NULL CHECK (octet_length(content) = size_bytes),
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX devbox_attachment_post_idx ON public.devbox_attachment (post_id);

CREATE TABLE public.devbox_comment (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    post_id            bigint NOT NULL REFERENCES public.devbox_post(id) ON DELETE CASCADE,
    parent_id          bigint REFERENCES public.devbox_comment(id),
    author_kind        text NOT NULL CHECK (author_kind IN ('staff', 'master', 'claude')),
    author_account_id  bigint REFERENCES public.auth_account(id),
    author_name        text NOT NULL CHECK (btrim(author_name) <> ''),
    body               text NOT NULL DEFAULT '' CHECK (char_length(body) <= 5000),
    status_from        text,
    status_to          text,
    public_to          boolean,
    created_at         timestamptz NOT NULL DEFAULT now(),
    edited_at          timestamptz,
    hidden_at          timestamptz,
    hidden_by          text,
    CHECK ((author_kind = 'staff') = (author_account_id IS NOT NULL)),
    -- 빈 댓글은 상태·공개 변경 기록일 때만
    CHECK (btrim(body) <> '' OR status_to IS NOT NULL OR public_to IS NOT NULL)
);
CREATE INDEX devbox_comment_post_idx ON public.devbox_comment (post_id, created_at);

COMMIT;
