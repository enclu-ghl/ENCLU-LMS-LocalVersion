-- AX-20261218-02 업무 매뉴얼 — 이전 판 복원(revert)을 이력 종류에 추가
-- 표·행은 바꾸지 않고 이력 종류 검사(CHECK)만 넓힌다.
-- 되돌리기(복원 기록이 없을 때만):
--   ALTER TABLE public.manual_article_revision DROP CONSTRAINT manual_article_revision_action_check,
--     ADD CONSTRAINT manual_article_revision_action_check
--     CHECK (action IN ('import','create','edit','move','hide','restore','reassign'));
BEGIN;

ALTER TABLE public.manual_article_revision DROP CONSTRAINT manual_article_revision_action_check;
ALTER TABLE public.manual_article_revision ADD CONSTRAINT manual_article_revision_action_check
    CHECK (action IN ('import', 'create', 'edit', 'move', 'hide', 'restore', 'reassign', 'revert'));

COMMIT;
