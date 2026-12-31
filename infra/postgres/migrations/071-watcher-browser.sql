-- The browser setup watcher (systems/web/frontend/src/watcher) stores what it sees through the watcher service.
-- It places no orders. Safe to re-run. The same statements are in infra/postgres/init/06-watcher.sql for fresh installs.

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
