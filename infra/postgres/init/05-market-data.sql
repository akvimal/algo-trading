-- Runs automatically on first container start (docker-entrypoint-initdb.d).
-- Each system gets its own schema so systems never share tables.

-- market-data's first-ever table - it was in-memory-cache-only by design
-- otherwise (instrument master, option-chain cache, live feeds - see its
-- README/CLAUDE.md). Added specifically for sentiment_history below; if
-- that ever gets removed, drop this whole file and the schema with it.
CREATE SCHEMA IF NOT EXISTS market_data;

-- One row per (exchange, symbol) per scheduled sentiment poll (see
-- app/scheduler.py's _record_sentiment_history) - the shell header's
-- sentiment badges' own OI-based bullish/bearish read, plus the
-- underlying's spot price at that same moment, so a past read can later
-- be checked against what price actually did afterward. Append-only,
-- never updated - a BIGSERIAL id is enough, nothing references a row by
-- id. Kept indefinitely for now (no retention job) - same as
-- signal_processing.raw_signal_payloads.
CREATE TABLE IF NOT EXISTS market_data.sentiment_history (
    id           BIGSERIAL PRIMARY KEY,
    recorded_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    exchange     TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    direction    TEXT NOT NULL,
    strength     TEXT,
    score_5m     DOUBLE PRECISION,
    score_15m    DOUBLE PRECISION,
    spot_price   DOUBLE PRECISION,
    -- The ATM strike's own call/put buildup classification at this
    -- snapshot (long_buildup/short_buildup/short_covering/long_unwinding
    -- or NULL) - see app.domain.sentiment._atm_buildups. Two separate
    -- columns, deliberately not merged into one - a rising call OI and a
    -- rising put OI mean different things.
    atm_call_buildup TEXT,
    atm_put_buildup  TEXT,
    error        TEXT
);

-- Every read of this table so far is "one symbol's history, newest or
-- oldest first" (see options.py's GET /options/sentiment-history) - this
-- covers that access path directly instead of a full-table scan.
CREATE INDEX IF NOT EXISTS idx_sentiment_history_symbol_time
    ON market_data.sentiment_history (symbol, recorded_at DESC);

-- Standalone price alerts (2026-09-04) - a user adds a level + a
-- direction on any tradeable symbol; app/scheduler.py's
-- _check_price_alerts polls the LTP every minute and, on a crossing,
-- pushes a Telegram message (app/domain/notify.py) then either
-- deactivates the alert (one-shot) or re-arms it (repeat=true). Independent
-- of the Live Chart's browser-only drawing-line alerts. user_id is
-- nullable (an alert added without a logged-in caller belongs to nobody
-- in particular - it still fires, to the one configured Telegram chat).
CREATE TABLE IF NOT EXISTS market_data.price_alerts (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           UUID,
    exchange          TEXT NOT NULL,
    symbol            TEXT NOT NULL,
    target_price      NUMERIC NOT NULL CHECK (target_price > 0),
    -- 'above' / 'below' fire once the LTP is on that side of target_price;
    -- 'cross' fires on either crossing (needs last_side to know which way).
    direction         TEXT NOT NULL CHECK (direction IN ('above', 'below', 'cross')),
    note              TEXT,
    repeat            BOOLEAN NOT NULL DEFAULT false,
    active            BOOLEAN NOT NULL DEFAULT true,
    -- 'above' / 'below' / NULL - which side the LTP was on at the last
    -- check, so a crossing (not just "currently past") is what fires.
    last_side         TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_triggered_at TIMESTAMPTZ,
    trigger_count     INTEGER NOT NULL DEFAULT 0,
    delivery_failures INTEGER NOT NULL DEFAULT 0,
    last_error        TEXT
);

CREATE INDEX IF NOT EXISTS idx_price_alerts_active
    ON market_data.price_alerts (active) WHERE active;

-- One row per underlying per news-cache refresh (see app/providers/news.py's
-- _refresh_crypto_bucket/_refresh_search_underlying) - the AI trend-relevance
-- digest (bias/bias_reason/digest) plus the scored articles it was built
-- from, so a past prediction can later be checked against what price
-- actually did (same "append-only, checked against reality later" purpose
-- as sentiment_history above). `articles` is the same shape GET /news
-- returns for `articles`, stored as JSONB rather than a child table since
-- it's never queried below the whole-row granularity.
CREATE TABLE IF NOT EXISTS market_data.news_history (
    id          BIGSERIAL PRIMARY KEY,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    underlying  TEXT NOT NULL,
    bias        TEXT NOT NULL,
    bias_reason TEXT NOT NULL,
    digest      TEXT NOT NULL,
    articles    JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_news_history_underlying_time
    ON market_data.news_history (underlying, recorded_at DESC);

-- One row per (symbol, snapshot_date) - the EOD OI-buildup screener's own
-- persisted history (see app/scheduler.py's _record_oi_eod_snapshot +
-- app/domain/oi_buildup.py). Dhan's option-chain API has no historical-OI
-- endpoint at all - this table IS the history, one EOD snapshot per NSE
-- F&O stock per trading day, built up going forward only (nothing before
-- this feature shipped can be backfilled). call_oi_change_pct/
-- put_oi_change_pct/price_change_pct/call_buildup/put_buildup are all
-- computed against the PREVIOUS row for that same symbol at write time -
-- this table is its own day-over-day reference, unlike DhanProvider's
-- in-memory OI history (resets on every backend restart). Kept
-- indefinitely (no retention job), same as sentiment_history/news_history
-- above.
CREATE TABLE IF NOT EXISTS market_data.oi_eod_snapshot (
    id                 BIGSERIAL PRIMARY KEY,
    snapshot_date      DATE NOT NULL,
    exchange           TEXT NOT NULL,
    symbol             TEXT NOT NULL,
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    spot_price         DOUBLE PRECISION,
    total_call_oi      BIGINT NOT NULL,
    total_put_oi       BIGINT NOT NULL,
    pcr                DOUBLE PRECISION,
    call_oi_change_pct DOUBLE PRECISION,
    put_oi_change_pct  DOUBLE PRECISION,
    price_change_pct   DOUBLE PRECISION,
    -- long_buildup/short_buildup/short_covering/long_unwinding or NULL -
    -- see app/domain/oi_summary.py's _classify_buildup for the mapping.
    -- Two separate columns, deliberately not merged into one - same
    -- reasoning as sentiment_history's atm_call_buildup/atm_put_buildup.
    call_buildup       TEXT,
    put_buildup        TEXT,
    -- The option's own premium change (near-the-money legs, weighted by open interest) and what it says about who moved the open interest:
    -- buying / writing / writers_covering / unwinding. Measured from migration 060 on; NULL before.
    call_premium_change_pct DOUBLE PRECISION,
    put_premium_change_pct  DOUBLE PRECISION,
    call_activity           TEXT,
    put_activity            TEXT,
    UNIQUE (symbol, snapshot_date)
);

-- GET /oi-buildup's two access patterns: "every symbol's latest date"
-- (idx on snapshot_date alone, via the UNIQUE constraint's own implicit
-- btree covering symbol+date already handles symbol-scoped lookups) and
-- "one symbol's last N days for its sparkline".
CREATE INDEX IF NOT EXISTS idx_oi_eod_snapshot_symbol_date
    ON market_data.oi_eod_snapshot (symbol, snapshot_date DESC);
CREATE INDEX IF NOT EXISTS idx_oi_eod_snapshot_date
    ON market_data.oi_eod_snapshot (snapshot_date);

-- Open interest by strike every five minutes through the NSE session, NIFTY and BANKNIFTY, nearest expiry, the strikes around the money (migration 058).
-- Dhan has no history of intraday OI, so this table is the history; built up going forward only. Pruned after 90 days by the recorder.
CREATE TABLE IF NOT EXISTS market_data.oi_strike_snapshot (
    id           BIGSERIAL PRIMARY KEY,
    recorded_at  TIMESTAMPTZ NOT NULL,
    exchange     TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    expiry       TEXT NOT NULL,
    spot_price   DOUBLE PRECISION NOT NULL,
    strike       DOUBLE PRECISION NOT NULL,
    ce_oi        BIGINT,
    pe_oi        BIGINT,
    ce_prev_oi   BIGINT,
    pe_prev_oi   BIGINT,
    ce_ltp       DOUBLE PRECISION,
    pe_ltp       DOUBLE PRECISION,
    ce_iv        DOUBLE PRECISION,
    pe_iv        DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS idx_oi_strike_snapshot_symbol_time ON market_data.oi_strike_snapshot (symbol, recorded_at DESC);

-- One row per (symbol, snapshot_date) - the EOD momentum/trend +
-- 52-week-proximity equity screener (see app/scheduler.py's
-- _record_equity_screener_snapshot + app/domain/equity_screener.py).
-- Unlike oi_eod_snapshot above, every metric here is recomputed fresh
-- each day from a trailing window fetched straight off Dhan's own
-- charts/historical endpoint (real multi-year daily bars, one request
-- per symbol, no chunking needed) - only the DERIVED read is persisted
-- here, not raw OHLCV, since Dhan itself already holds that history.
-- Covers ALL NSE-listed equities (~2000), not just the F&O subset
-- oi_eod_snapshot is scoped to.
CREATE TABLE IF NOT EXISTS market_data.equity_screener_snapshot (
    id                 BIGSERIAL PRIMARY KEY,
    snapshot_date      DATE NOT NULL,
    exchange           TEXT NOT NULL,
    symbol             TEXT NOT NULL,
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    close              DOUBLE PRECISION NOT NULL,
    pct_change_5d      DOUBLE PRECISION,
    pct_change_20d     DOUBLE PRECISION,
    adx                DOUBLE PRECISION,
    -- trending_up/trending_down/ranging/transitional - see
    -- app/domain/regime.py's Regime literal (the same read backing the
    -- Live Chart's own regime badge).
    regime             TEXT,
    high_52w           DOUBLE PRECISION,
    low_52w            DOUBLE PRECISION,
    pct_from_52w_high  DOUBLE PRECISION,
    pct_from_52w_low   DOUBLE PRECISION,
    -- near_52w_high/near_52w_low or NULL (mid-range, or not enough
    -- history yet - see MIN_BARS_FOR_52W_PROXIMITY).
    proximity          TEXT,
    -- Cheap, already-available tags (DhanProvider.list_fno_stock_underlyings,
    -- app/providers/nse_indices.py's synced constituent lists) - the base
    -- filters the (upcoming) custom expression screener needs alongside a
    -- typed condition. index_memberships is comma-joined ("NIFTY50,NIFTY100")
    -- rather than an array column - see app/adapters/db/models.py.
    is_fno             BOOLEAN NOT NULL DEFAULT false,
    index_memberships  TEXT,
    -- descriptive filter/sort fields (migration 048)
    avg_turnover_cr    DOUBLE PRECISION,
    ret_3m_pct         DOUBLE PRECISION,
    mom_12_1_pct       DOUBLE PRECISION,
    rsi3               DOUBLE PRECISION,
    dist_ema20_pct     DOUBLE PRECISION,
    atr_pct            DOUBLE PRECISION,
    vol_ratio          DOUBLE PRECISION,
    UNIQUE (symbol, snapshot_date)
);

CREATE INDEX IF NOT EXISTS idx_equity_screener_snapshot_symbol_date
    ON market_data.equity_screener_snapshot (symbol, snapshot_date DESC);
CREATE INDEX IF NOT EXISTS idx_equity_screener_snapshot_date
    ON market_data.equity_screener_snapshot (snapshot_date);

-- A rolling raw-OHLCV cache, refreshed from the SAME Dhan candles the
-- screener snapshot job above already fetches (no extra provider calls) -
-- see app/adapters/db/models.py's EquityDailyBar for why raw bars are kept
-- here rather than only more derived columns (an arbitrary user-typed
-- screener expression can name any EMA period or lookback window - there is
-- no fixed set of precomputed columns that covers every expression someone
-- might type). Pruned to a rolling window by the scheduler job.
CREATE TABLE IF NOT EXISTS market_data.equity_daily_bar (
    id       BIGSERIAL PRIMARY KEY,
    symbol   TEXT NOT NULL,
    exchange TEXT NOT NULL,
    bar_date DATE NOT NULL,
    open     DOUBLE PRECISION NOT NULL,
    high     DOUBLE PRECISION NOT NULL,
    low      DOUBLE PRECISION NOT NULL,
    close    DOUBLE PRECISION NOT NULL,
    volume   DOUBLE PRECISION NOT NULL,
    UNIQUE (symbol, bar_date)
);
CREATE INDEX IF NOT EXISTS idx_equity_daily_bar_symbol_date
    ON market_data.equity_daily_bar (symbol, bar_date DESC);

-- A saved custom equity screen - a typed condition (app/domain/
-- screener_expr.py) + a label + optional base-universe filters, owned by
-- exactly one user (never anonymous/shared - decided with the user).
-- NULL on is_fno/index_membership/min_price/max_price means "no filter on
-- that dimension", not "false"/"none".
CREATE TABLE IF NOT EXISTS market_data.custom_screens (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL,
    label            TEXT NOT NULL,
    expression       TEXT NOT NULL,
    is_fno           BOOLEAN,
    index_membership TEXT,
    min_price        DOUBLE PRECISION,
    max_price        DOUBLE PRECISION,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_custom_screens_user ON market_data.custom_screens (user_id, created_at DESC);

-- A log of every background-job run (the nightly snapshots, instrument sync, token renewal, sentiment recorder): one
-- row per run, opened as 'running' with a moving done/total and closed with how it ended. See migration 036 and
-- app/domain/job_tracker.py.
CREATE TABLE IF NOT EXISTS market_data.job_runs (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id       TEXT NOT NULL,
    label        TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'partial', 'failed', 'skipped', 'interrupted')),
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    total        INTEGER,
    done         INTEGER NOT NULL DEFAULT 0,
    tally        JSONB,
    message      TEXT
);
CREATE INDEX IF NOT EXISTS idx_job_runs_job_started ON market_data.job_runs (job_id, started_at DESC);

-- The morning pre-market bias report, one row per IST day. See migration 037 and app/domain/premarket_report.py.
CREATE TABLE IF NOT EXISTS market_data.premarket_reports (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    day          DATE NOT NULL UNIQUE,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    bias         TEXT NOT NULL CHECK (bias IN ('bullish', 'bearish', 'neutral')),
    agree        BOOLEAN,
    model        TEXT,
    ai_error     TEXT,
    inputs       JSONB NOT NULL,
    rules        JSONB NOT NULL,
    ai           JSONB,
    macro        JSONB
);

-- Which OpenRouter model each AI task uses. See migration 038 and app/domain/ai_models.py.
CREATE TABLE IF NOT EXISTS market_data.ai_model_settings (
    task        TEXT PRIMARY KEY,
    model       TEXT NOT NULL CHECK (btrim(model) <> ''),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by  UUID
);

-- AI summaries of linked RBI speeches/releases, one per item. See migration 040 and app/domain/rbi_reader.py.
CREATE TABLE IF NOT EXISTS market_data.rbi_summaries (
    url         TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    title       TEXT NOT NULL,
    published   TIMESTAMPTZ,
    stance      TEXT NOT NULL CHECK (stance IN ('hawkish', 'dovish', 'neutral', 'not about policy')),
    summary     TEXT NOT NULL,
    rates       TEXT,
    model       TEXT,
    read_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    text_hash   TEXT
);
CREATE INDEX IF NOT EXISTS idx_rbi_summaries_text_hash ON market_data.rbi_summaries (text_hash);

-- Process each piece of news once. See migration 041, app/domain/rbi_reader.py and app/domain/news_scores.py.
CREATE TABLE IF NOT EXISTS market_data.rbi_read_attempts (
    url              TEXT PRIMARY KEY,
    attempts         INTEGER NOT NULL DEFAULT 0,
    last_attempt_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error       TEXT
);

CREATE TABLE IF NOT EXISTS market_data.news_article_scores (
    underlying       TEXT NOT NULL,
    url              TEXT NOT NULL,
    relevant         BOOLEAN NOT NULL,
    relevance_score  INTEGER,
    why              TEXT,
    scored_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (underlying, url)
);
CREATE INDEX IF NOT EXISTS idx_news_article_scores_scored_at ON market_data.news_article_scores (scored_at);

-- Each user's own Telegram chat for their price alerts. See migration 042 and app/domain/price_alerts.py.
CREATE TABLE IF NOT EXISTS market_data.alert_channels (
    user_id           UUID PRIMARY KEY,
    telegram_chat_id  TEXT NOT NULL CHECK (telegram_chat_id ~ '^-?[0-9]{3,20}$'),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    zone_alerts       TEXT NOT NULL DEFAULT 'all' CHECK (zone_alerts IN ('all', 'close', 'off'))
);

-- Ideas published from notes to a Telegram channel (operator only). See migration 043 and app/domain/ideas.py.
CREATE TABLE IF NOT EXISTS market_data.ideas_destination (
    id                SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    telegram_chat_id  TEXT NOT NULL,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by        UUID
);

CREATE TABLE IF NOT EXISTS market_data.published_ideas (
    note_id         UUID PRIMARY KEY,
    published_by    UUID NOT NULL,
    chat_id         TEXT NOT NULL,
    message_ids     JSONB NOT NULL,
    text            TEXT NOT NULL,
    has_image       BOOLEAN NOT NULL DEFAULT false,
    published_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    unpublished_at  TIMESTAMPTZ
);

-- Telegram notifications a person subscribes to, and the log that sends each item once. See migration 044 and app/domain/notifications.py.
CREATE TABLE IF NOT EXISTS market_data.notification_subscriptions (
    user_id     UUID NOT NULL,
    category    TEXT NOT NULL,
    enabled     BOOLEAN NOT NULL DEFAULT false,
    params      JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, category)
);

CREATE TABLE IF NOT EXISTS market_data.notification_log (
    user_id          UUID NOT NULL,
    category         TEXT NOT NULL,
    dedupe_key       TEXT NOT NULL,
    text             TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at          TIMESTAMPTZ,
    attempts         INTEGER NOT NULL DEFAULT 0,
    last_attempt_at  TIMESTAMPTZ,
    last_error       TEXT,
    PRIMARY KEY (user_id, category, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_notification_log_pending ON market_data.notification_log (created_at) WHERE sent_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_notification_log_user ON market_data.notification_log (user_id, created_at DESC);

-- Zones and levels armed on a chart, watched by the server. See migration 046 and app/domain/zone_watch.py.
CREATE TABLE IF NOT EXISTS market_data.zone_watches (
    id               UUID PRIMARY KEY,
    user_id          UUID NOT NULL,
    exchange         TEXT NOT NULL,
    symbol           TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('zone', 'line')),
    lo               NUMERIC NOT NULL,
    hi               NUMERIC NOT NULL,
    interval         TEXT NOT NULL DEFAULT '15min',
    role             TEXT,
    last_state       TEXT,
    last_checked_at  TIMESTAMPTZ,
    last_bar_checked TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    alerts           TEXT NOT NULL DEFAULT 'all' CHECK (alerts IN ('all', 'close', 'off')),
    UNIQUE (user_id, exchange, symbol, kind, lo, hi)
);
CREATE INDEX IF NOT EXISTS idx_zone_watches_symbol ON market_data.zone_watches (exchange, symbol);

CREATE TABLE IF NOT EXISTS market_data.zone_events (
    id           BIGSERIAL PRIMARY KEY,
    watch_id     UUID,
    user_id      UUID NOT NULL,
    exchange     TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    kind         TEXT NOT NULL,
    lo           NUMERIC NOT NULL,
    hi           NUMERIC NOT NULL,
    role         TEXT,
    event        TEXT NOT NULL CHECK (event IN ('touch', 'held', 'broke', 'inside')),
    at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    bar_time     TIMESTAMPTZ,
    approach     TEXT,
    extreme      NUMERIC,
    close        NUMERIC,
    dedupe_key   TEXT NOT NULL,
    notified     BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (user_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_zone_events_user_day ON market_data.zone_events (user_id, at DESC);

-- The nightly "F&O stocks at a demand or supply zone" shortlist. See migration 047 and app/domain/zone_scan.py.
CREATE TABLE IF NOT EXISTS market_data.zone_scan (
    id                 BIGSERIAL PRIMARY KEY,
    snapshot_date      DATE NOT NULL,
    exchange           TEXT NOT NULL,
    symbol             TEXT NOT NULL,
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    close              DOUBLE PRECISION NOT NULL,
    daily_trend        TEXT NOT NULL,
    weekly_trend       TEXT,
    weekly_bars        INTEGER NOT NULL DEFAULT 0,
    zone_kind          TEXT CHECK (zone_kind IN ('demand', 'supply')),
    zone_proximal      DOUBLE PRECISION,
    zone_distal        DOUBLE PRECISION,
    zone_position      TEXT CHECK (zone_position IN ('inside', 'approaching')),
    zone_distance_pct  DOUBLE PRECISION,
    zone_distance_atr  DOUBLE PRECISION,
    weekly_zone        BOOLEAN NOT NULL DEFAULT false,
    weekly_agrees      BOOLEAN NOT NULL DEFAULT false,
    call_buildup       TEXT,
    put_buildup        TEXT,
    oi_agrees          BOOLEAN,
    tier               TEXT CHECK (tier IN ('A', 'B', 'C')),
    UNIQUE (symbol, snapshot_date)
);
CREATE INDEX IF NOT EXISTS idx_zone_scan_date ON market_data.zone_scan (snapshot_date);
CREATE INDEX IF NOT EXISTS idx_zone_scan_date_tier ON market_data.zone_scan (snapshot_date, tier);

-- The 1-3 day OI swing shadow log (migration 063, app/domain/oi_swing_shadow.py): what a rule-following bot would have done each night, and what happened.
CREATE TABLE IF NOT EXISTS market_data.oi_swing_shadow (
    id             BIGSERIAL PRIMARY KEY,
    snapshot_date  DATE NOT NULL,
    exchange       TEXT NOT NULL DEFAULT 'NSE',
    symbol         TEXT NOT NULL,
    direction      TEXT NOT NULL CHECK (direction IN ('LONG', 'SHORT')),
    taken          BOOLEAN NOT NULL,
    skip_reason    TEXT,
    score          DOUBLE PRECISION,
    tier           TEXT,
    criteria       JSONB NOT NULL,
    ref_close      DOUBLE PRECISION NOT NULL,
    stop_price     DOUBLE PRECISION NOT NULL,
    risk_pct       DOUBLE PRECISION,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- the outcome, NULL until it is known
    resolved_at    TIMESTAMPTZ,
    result         TEXT CHECK (result IN ('target', 'stop', 'time', 'invalid')),
    entry_price    DOUBLE PRECISION,
    exit_price     DOUBLE PRECISION,
    exit_day       SMALLINT,
    r_multiple     DOUBLE PRECISION,
    mfe_r          DOUBLE PRECISION,
    mae_r          DOUBLE PRECISION,
    UNIQUE (symbol, snapshot_date)
);
CREATE INDEX IF NOT EXISTS idx_oi_swing_shadow_date ON market_data.oi_swing_shadow (snapshot_date);
CREATE INDEX IF NOT EXISTS idx_oi_swing_shadow_open ON market_data.oi_swing_shadow (snapshot_date) WHERE result IS NULL;

-- Admin-maintained exchange holidays, layered over app/data/india_calendar.json (migration 068).
CREATE TABLE IF NOT EXISTS market_data.market_holidays (
    holiday_date  DATE PRIMARY KEY,
    name          TEXT NOT NULL,
    nse           TEXT NOT NULL DEFAULT 'closed' CHECK (nse IN ('closed', 'special', 'open')),
    mcx           TEXT NOT NULL DEFAULT 'closed' CHECK (mcx IN ('closed', 'morning_closed', 'special', 'open')),
    detail        TEXT,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS market_data.oi_spread_shadow (
    id bigserial PRIMARY KEY,
    snapshot_date date NOT NULL,
    symbol text NOT NULL,
    ref_close double precision NOT NULL,
    price_change_pct double precision NOT NULL,
    oi_change_pct double precision NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    entry_spot double precision,
    expiry date,
    short_strike double precision,
    long_strike double precision,
    short_bid double precision,
    long_ask double precision,
    credit double precision,
    lot_size integer,
    note text,
    resolved_at timestamptz,
    exit_close double precision,
    move_pct double precision,
    below_short boolean,
    close_cost double precision,
    pnl_per_share double precision,
    UNIQUE (symbol, snapshot_date)
);

-- The end-of-day mover scan: fundamental scores, price plans with their paper trades, and each plan's events
-- (market-data app/domain/mover_scan.py). Places no orders.
CREATE TABLE IF NOT EXISTS market_data.stock_fundamentals (
    id bigserial PRIMARY KEY,
    symbol text NOT NULL,
    scored_on date NOT NULL,
    scale_version text NOT NULL,
    total double precision,
    coverage integer NOT NULL,
    parts jsonb NOT NULL,
    inputs jsonb NOT NULL,
    source text NOT NULL,
    reason text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS stock_fundamentals_symbol_idx ON market_data.stock_fundamentals (symbol, scored_on DESC);

CREATE TABLE IF NOT EXISTS market_data.stock_plans (
    id bigserial PRIMARY KEY,
    symbol text NOT NULL,
    analysed_on date NOT NULL,
    fundamentals_id bigint REFERENCES market_data.stock_fundamentals (id),
    day_change_pct double precision NOT NULL,
    close double precision NOT NULL,
    atr double precision NOT NULL,
    entry_lo double precision,
    entry_hi double precision,
    entry double precision,
    stop double precision,
    initial_stop double precision,
    target1 double precision,
    target2 double precision,
    reward_risk double precision,
    status text NOT NULL,
    status_reason text,
    expires_on date NOT NULL,
    zones jsonb NOT NULL,
    last_bar_at timestamptz NOT NULL,
    quantity integer,
    entry_price double precision,
    entry_at timestamptz,
    highest_close double precision,
    half_exit_price double precision,
    half_exit_at timestamptz,
    exit_price double precision,
    exit_at timestamptz,
    exit_reason text,
    pnl double precision,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (symbol, analysed_on)
);
-- One live plan per stock.
CREATE UNIQUE INDEX IF NOT EXISTS stock_plans_one_live_idx ON market_data.stock_plans (symbol) WHERE status IN ('waiting', 'open', 'trailing');

CREATE TABLE IF NOT EXISTS market_data.stock_plan_events (
    id bigserial PRIMARY KEY,
    plan_id bigint NOT NULL REFERENCES market_data.stock_plans (id) ON DELETE CASCADE,
    at timestamptz NOT NULL DEFAULT now(),
    event text NOT NULL,
    detail text NOT NULL
);
CREATE INDEX IF NOT EXISTS stock_plan_events_plan_idx ON market_data.stock_plan_events (plan_id, id);
