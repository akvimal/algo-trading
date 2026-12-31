-- Runs automatically on first container start (docker-entrypoint-initdb.d).
CREATE SCHEMA IF NOT EXISTS watcher;

-- One row (id = 1): the stop switch, the settings and the runner's heartbeat.
CREATE TABLE IF NOT EXISTS watcher.settings (
    id                  SMALLINT PRIMARY KEY CHECK (id = 1),
    running             BOOLEAN NOT NULL DEFAULT TRUE,
    symbols             TEXT NOT NULL DEFAULT 'BTCUSD,ETHUSD',
    entry_interval      TEXT NOT NULL DEFAULT '3min',
    structure_interval  TEXT NOT NULL DEFAULT '15min',
    swing_lookback      INTEGER NOT NULL DEFAULT 5,
    ob_lookback         INTEGER NOT NULL DEFAULT 20,
    min_risk_reward     DOUBLE PRECISION NOT NULL DEFAULT 1.5,
    oi_rule             TEXT NOT NULL DEFAULT 'agree',
    oi_window           TEXT NOT NULL DEFAULT '15m',
    window_from         TIME,
    window_to           TIME,
    heartbeat_at        TIMESTAMPTZ
);
INSERT INTO watcher.settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS watcher.order_blocks (
    symbol      TEXT NOT NULL,
    interval    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    origin_at   TIMESTAMPTZ NOT NULL,
    proximal    DOUBLE PRECISION NOT NULL,
    distal      DOUBLE PRECISION NOT NULL,
    first_seen  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, interval, kind, origin_at)
);

-- setup_id is the zone's identity, so one zone can produce one setup, ever.
CREATE TABLE IF NOT EXISTS watcher.setups (
    setup_id    TEXT PRIMARY KEY,
    symbol      TEXT NOT NULL,
    direction   TEXT NOT NULL,
    bar_at      TIMESTAMPTZ NOT NULL,
    entry       DOUBLE PRECISION NOT NULL,
    stop_loss   DOUBLE PRECISION NOT NULL,
    target      DOUBLE PRECISION NOT NULL,
    risk_reward DOUBLE PRECISION NOT NULL,
    oi_score    DOUBLE PRECISION,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- What the watcher saw on each entry candle, once per candle.
CREATE TABLE IF NOT EXISTS watcher.observations (
    symbol      TEXT NOT NULL,
    interval    TEXT NOT NULL,
    bar_at      TIMESTAMPTZ NOT NULL,
    outcome     TEXT NOT NULL,
    reason      TEXT NOT NULL,
    trend       TEXT,
    oi_score    DOUBLE PRECISION,
    close       DOUBLE PRECISION,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, interval, bar_at)
);
CREATE INDEX IF NOT EXISTS observations_bar_at ON watcher.observations (bar_at DESC);

-- One row per instrument per closed 3m candle; data holds structures, zones, OI, RSI and the rest.
CREATE TABLE IF NOT EXISTS watcher.browser_observations (
    symbol      TEXT NOT NULL,
    bar_at      TIMESTAMPTZ NOT NULL,
    outcome     TEXT NOT NULL,
    reason      TEXT NOT NULL,
    data        JSONB NOT NULL,
    PRIMARY KEY (symbol, bar_at)
);
CREATE INDEX IF NOT EXISTS browser_observations_bar_at ON watcher.browser_observations (bar_at DESC);

-- setup_id is the setup's identity: a second copy (a reload, another computer) is ignored.
CREATE TABLE IF NOT EXISTS watcher.browser_setups (
    setup_id    TEXT PRIMARY KEY,
    symbol      TEXT NOT NULL,
    bar_at      TIMESTAMPTZ NOT NULL,
    data        JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Every order block detected, with when and how it ended.
CREATE TABLE IF NOT EXISTS watcher.browser_blocks (
    symbol      TEXT NOT NULL,
    origin_at   TIMESTAMPTZ NOT NULL,
    side        TEXT NOT NULL,
    data        JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, origin_at, side)
);

-- The NSE watch journal (migration 072).
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_heartbeat_at TIMESTAMPTZ;

-- One row per candle judged.
CREATE TABLE IF NOT EXISTS watcher.journal_checks (
    id            BIGSERIAL PRIMARY KEY,
    user_id       TEXT NOT NULL DEFAULT '',
    exchange      TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    day           DATE NOT NULL,
    bar_at        TIMESTAMPTZ NOT NULL,
    verdict       TEXT NOT NULL,
    reason        TEXT NOT NULL,
    zone_tf       TEXT,
    test_number   INTEGER,
    entry         DOUBLE PRECISION,
    stop          DOUBLE PRECISION,
    target        DOUBLE PRECISION,
    snapshot      JSONB NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, exchange, symbol, rules_version, bar_at)
);
CREATE INDEX IF NOT EXISTS journal_checks_day ON watcher.journal_checks (day, symbol);

-- One row per setup, entered or skipped. client_ref is also the paper order's identity.
CREATE TABLE IF NOT EXISTS watcher.journal_setups (
    id            BIGSERIAL PRIMARY KEY,
    user_id       TEXT NOT NULL DEFAULT '',
    exchange      TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    day           DATE NOT NULL,
    bar_at        TIMESTAMPTZ NOT NULL,
    verdict       TEXT NOT NULL,
    reason        TEXT NOT NULL,
    zone_tf       TEXT,
    test_number   INTEGER,
    entry         DOUBLE PRECISION,
    stop          DOUBLE PRECISION,
    target        DOUBLE PRECISION,
    snapshot      JSONB NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    client_ref     TEXT NOT NULL UNIQUE,
    zone_kind      TEXT NOT NULL,
    zone_origin_at TEXT NOT NULL,
    direction      TEXT NOT NULL,
    initial_stop   DOUBLE PRECISION NOT NULL,
    status         TEXT NOT NULL,
    status_reason  TEXT,
    order_id       TEXT,
    moves          JSONB NOT NULL DEFAULT '[]'::jsonb,
    time_stop_alerted BOOLEAN NOT NULL DEFAULT false,
    exit_reason    TEXT,
    pnl            DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS journal_setups_day ON watcher.journal_setups (day, symbol);

-- The NSE watch job's switches (migration 074).
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_enabled BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_orders_enabled BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_interval_minutes SMALLINT NOT NULL DEFAULT 1 CHECK (nse_interval_minutes IN (1, 3, 5));
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_enabled BOOLEAN NOT NULL DEFAULT false;

-- NIFTY EMA crossover (migration 076) (systems/watcher/backend/app/ema_job.py): its switches and one row per cross.
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS ema_enabled BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS ema_orders_enabled BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS watcher.ema_trades (
    id             BIGSERIAL PRIMARY KEY,
    user_id        TEXT NOT NULL DEFAULT '',
    symbol         TEXT NOT NULL,
    rules_version  TEXT NOT NULL,
    day            DATE NOT NULL,
    bar_at         TIMESTAMPTZ NOT NULL,
    direction      TEXT NOT NULL,
    entry          DOUBLE PRECISION NOT NULL,
    initial_stop   DOUBLE PRECISION NOT NULL,
    stop           DOUBLE PRECISION NOT NULL,
    status         TEXT NOT NULL,
    status_reason  TEXT,
    client_ref     TEXT NOT NULL UNIQUE,
    order_id       TEXT,
    moves          JSONB NOT NULL DEFAULT '[]'::jsonb,
    entry_premium  DOUBLE PRECISION,
    exit_premium   DOUBLE PRECISION,
    exit_reason    TEXT,
    pnl            DOUBLE PRECISION,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ema_trades_day ON watcher.ema_trades (day);

-- The MCX EMA crossover's switches, migration 077 (systems/watcher/backend/app/ema_job.py).
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_ema_enabled BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_ema_orders_enabled BOOLEAN NOT NULL DEFAULT false;

-- 079: end-of-session summary sent markers.
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_summary_day date;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_summary_day date;
