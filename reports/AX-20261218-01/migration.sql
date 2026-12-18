-- AX-20261218-01 개발 소통 창구 — 전원 공개·역할별 권한·Claude 대행 답글 초안(팀장 승인)
-- 기존 표는 바꾸지 않는다(devbox_post.is_public은 남겨 두되 더 이상 쓰지 않음).
-- 되돌리기:
--   DROP TABLE public.devbox_claude_draft;
BEGIN;

CREATE TABLE public.devbox_claude_draft (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    post_id       bigint NOT NULL REFERENCES public.devbox_post(id) ON DELETE CASCADE,
    expect_status text NOT NULL,
    status_to     text NOT NULL CHECK (status_to IN ('접수', '검토 중', '반영 예정', '반영 완료', '수정 요청', '참고만')),
    body          text NOT NULL DEFAULT '' CHECK (char_length(body) <= 5000),
    fingerprint   text NOT NULL,                -- 초안을 만든 때의 글·댓글 상태(바뀌면 승인 거부)
    created_at    timestamptz NOT NULL DEFAULT now(),
    decided_at    timestamptz,
    decided_by    text,
    decision      text CHECK (decision IN ('approved', 'rejected', 'replaced')),
    comment_id    bigint REFERENCES public.devbox_comment(id),
    CHECK ((decided_at IS NULL) = (decision IS NULL)),
    CHECK (decision IS DISTINCT FROM 'approved' OR comment_id IS NOT NULL),
    CHECK (btrim(body) <> '' OR status_to <> expect_status)
);
-- 글 하나에 결정 안 된 초안은 하나만
CREATE UNIQUE INDEX devbox_claude_draft_pending_uq ON public.devbox_claude_draft (post_id) WHERE decided_at IS NULL;

COMMIT;
