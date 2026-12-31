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
