-- The NSE watch job's journal (systems/watcher app/nse_job.py). Safe to re-run; the same statements are in
-- infra/postgres/init/06-watcher.sql for fresh installs.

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
