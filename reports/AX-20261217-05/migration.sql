-- AX-20261217-05 매뉴얼 아카이브 — 새 표 5개 (기존 표 변경 없음)
-- 적용 전 pg_dump 백업, 사용자 승인 후 적용. 매뉴얼 내용은 이 파일·저장소에 넣지 않고 가져오기 도구로 DB에만 넣는다.
-- 되돌리기(글·이력·원본 조각이 모두 사라지므로 먼저 백업):
--   DROP TABLE public.manual_source, public.manual_article_revision, public.manual_article, public.manual_section, public.manual;
BEGIN;

CREATE TABLE public.manual (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_key  text NOT NULL UNIQUE,                     -- kse · ezadmin · logistics · jqsm · sysops
    title       text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 120),
    restricted  boolean NOT NULL DEFAULT false,           -- true = 실제 마스터만 읽음
    sort        integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.manual_section (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    manual_id   bigint NOT NULL REFERENCES public.manual(id) ON DELETE CASCADE,
    source_key  text,                                     -- 가져온 섹션만. 직접 만든 섹션은 NULL
    title       text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 120),
    sort        integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (manual_id, source_key)
);
CREATE INDEX manual_section_sort_idx ON public.manual_section (manual_id, sort);

CREATE TABLE public.manual_article (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    section_id         bigint NOT NULL REFERENCES public.manual_section(id),
    source_key         text UNIQUE,                       -- 가져온 글만
    title              text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    menu_path          text CHECK (menu_path IS NULL OR char_length(menu_path) <= 300),
    body_md            text NOT NULL CHECK (char_length(btrim(body_md)) BETWEEN 1 AND 50000),
    search_text        text NOT NULL DEFAULT '',
    tags               text[] NOT NULL DEFAULT '{}',
    favorite           boolean NOT NULL DEFAULT false,
    sort               integer NOT NULL DEFAULT 0,
    author_kind        text NOT NULL CHECK (author_kind IN ('staff', 'master', 'import')),
    author_account_id  bigint REFERENCES public.auth_account(id),
    author_name        text NOT NULL CHECK (btrim(author_name) <> ''),
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz,
    updated_by         text,
    hidden_at          timestamptz,
    hidden_by          text,
    version            integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK ((author_kind = 'staff') = (author_account_id IS NOT NULL))
);
CREATE INDEX manual_article_section_idx ON public.manual_article (section_id, sort, id);

CREATE TABLE public.manual_article_revision (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    article_id        bigint NOT NULL REFERENCES public.manual_article(id) ON DELETE CASCADE,
    version           integer NOT NULL,
    action            text NOT NULL CHECK (action IN ('import', 'create', 'edit', 'move', 'hide', 'restore', 'reassign')),
    section_id        bigint NOT NULL,
    title             text NOT NULL,
    menu_path         text,
    body_md           text NOT NULL,
    tags              text[] NOT NULL DEFAULT '{}',
    -- 그 판의 작성자 스냅숏(작성자 변경 전후를 이력만으로 복원, Codex 검토 2)
    author_kind       text NOT NULL CHECK (author_kind IN ('staff', 'master', 'import')),
    author_account_id bigint REFERENCES public.auth_account(id),
    author_name       text NOT NULL,
    actor_kind        text NOT NULL CHECK (actor_kind IN ('staff', 'master', 'import')),
    actor_account_id  bigint REFERENCES public.auth_account(id),
    actor_name        text NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (article_id, version)
);

CREATE TABLE public.manual_source (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    manual_id       bigint NOT NULL REFERENCES public.manual(id) ON DELETE CASCADE,
    article_id      bigint REFERENCES public.manual_article(id) ON DELETE CASCADE,
    source_key      text NOT NULL UNIQUE,
    sha256          text NOT NULL,
    parser_version  text NOT NULL,
    raw_html        text NOT NULL DEFAULT '',             -- 재파싱·대조용. 화면에 표시하지 않는다
    import_run      text NOT NULL,
    imported_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX manual_source_article_idx ON public.manual_source (article_id);

COMMIT;
