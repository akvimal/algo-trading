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
