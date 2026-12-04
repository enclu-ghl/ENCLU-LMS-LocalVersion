-- AX-20261203-02 ② 브랜드 표 3개 (사용자 승인 2026-12-04, 적용 전 pg_dump 백업 enclu_scm_20261204.sql.gz)
-- 기존 표는 바꾸지 않는다. 되돌리기: DROP TABLE product_brand, brand_alias, brand;
BEGIN;

-- ① 브랜드 목록. 상품명 첫 단어(앞 태그·붙은 괄호 제거)마다 한 줄.
--    status: unconfirmed = 상품명에서 뽑기만 함 / confirmed = 노션·사람이 브랜드로 확인
--            / not_brand = 브랜드 아님(자사 물품) → 이 줄에 연결된 상품은 '기타(자사·미분류)'로 집계
--    첫 단어가 다르면 다른 브랜드(VT ≠ 브이티, 사용자 결정 2026-12-04). brand_key = 대소문자·공백 무시 키.
CREATE TABLE public.brand (
    brand_id         serial PRIMARY KEY,
    name             text NOT NULL CHECK (btrim(name) <> ''),
    brand_key        text NOT NULL UNIQUE CHECK (brand_key <> ''),
    status           text NOT NULL DEFAULT 'unconfirmed'
                     CHECK (status IN ('unconfirmed', 'confirmed', 'not_brand')),
    notion_option_id text UNIQUE,
    updated_at       timestamptz NOT NULL DEFAULT now()
);

-- ② 오타 교정표. 상품명 오타 키 → 올바른 브랜드 (예: 닥터초이스솔류션 → 닥터초이스솔루션).
CREATE TABLE public.brand_alias (
    alias_key  text PRIMARY KEY CHECK (alias_key <> ''),
    brand_id   integer NOT NULL REFERENCES public.brand (brand_id),
    alias_raw  text NOT NULL,
    note       text NOT NULL DEFAULT '',
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- ③ 상품별 브랜드 연결. 상품명이 바뀌면(product_name_at과 다르면) 다시 계산한다.
--    method: auto = 첫 단어 자동 / alias = 오타 교정 / manual = 사람이 지정 / none = 후보 없음
--    exclude_forecast: [시딩] 상품은 수요예측 제외(사용자 결정 2026-12-04, 샘플·사은품은 포함)
CREATE TABLE public.product_brand (
    wms_product_code text PRIMARY KEY REFERENCES public.scm_product (wms_product_code) ON DELETE CASCADE,
    product_name_at  text NOT NULL,
    candidate_raw    text NOT NULL DEFAULT '',
    brand_id         integer REFERENCES public.brand (brand_id),
    method           text NOT NULL CHECK (method IN ('auto', 'alias', 'manual', 'none')),
    exclude_forecast boolean NOT NULL DEFAULT false,
    exclude_reason   text NOT NULL DEFAULT '',
    updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX product_brand_brand_idx ON public.product_brand (brand_id);

COMMIT;
