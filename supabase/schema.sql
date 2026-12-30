-- Supabase Postgres schema for Nhịp Trẻ Threads Affiliate Engine (v0.4.0)
-- Backend-only tables accessed via Supabase secret key (sb_secret_...); anon/authenticated revoked & RLS enabled.

CREATE TABLE IF NOT EXISTS public.seen_news (
    item_id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'seen'
);
CREATE INDEX IF NOT EXISTS idx_seen_news_status
    ON public.seen_news (status);

CREATE TABLE IF NOT EXISTS public.price_history (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id TEXT NOT NULL,
    source TEXT NOT NULL,
    sale_price BIGINT NOT NULL,
    original_price BIGINT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_price_history_product
    ON public.price_history (product_id, recorded_at DESC);

CREATE TABLE IF NOT EXISTS public.published_deals (
    product_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    last_published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.drafts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    content_json JSONB NOT NULL,
    news_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    deal_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    admin_message_id BIGINT,
    published_targets_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_drafts_status_id
    ON public.drafts (status, id DESC);

CREATE TABLE IF NOT EXISTS public.publish_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    draft_id BIGINT NOT NULL REFERENCES public.drafts(id) ON DELETE CASCADE,
    target TEXT NOT NULL,
    external_id TEXT NOT NULL DEFAULT '',
    success BOOLEAN NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_publish_logs_draft_id
    ON public.publish_logs (draft_id);

CREATE TABLE IF NOT EXISTS public.curated_deals (
    product_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL DEFAULT 'direct',
    title TEXT NOT NULL,
    sale_price BIGINT NOT NULL DEFAULT 0,
    original_price BIGINT NOT NULL DEFAULT 0,
    discount_pct INT NOT NULL DEFAULT 0,
    shop_name TEXT NOT NULL DEFAULT '',
    voucher_note TEXT NOT NULL DEFAULT '',
    affiliate_url TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_curated_deals_active
    ON public.curated_deals (active, created_at DESC);

CREATE TABLE IF NOT EXISTS public.bot_state (
    chat_id TEXT PRIMARY KEY,
    state_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.runtime_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    expires_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.seen_news ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.price_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.published_deals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.publish_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.curated_deals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.bot_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.runtime_config ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE
    public.seen_news,
    public.price_history,
    public.published_deals,
    public.drafts,
    public.publish_logs,
    public.curated_deals,
    public.bot_state,
    public.runtime_config
FROM anon, authenticated;
