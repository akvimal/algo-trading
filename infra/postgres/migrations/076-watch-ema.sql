-- NIFTY EMA crossover (systems/watcher/backend/app/ema_job.py): its switches and one row per cross.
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
