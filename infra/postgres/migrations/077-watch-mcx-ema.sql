-- The MCX EMA crossover's switches (systems/watcher/backend/app/ema_job.py).
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_ema_enabled BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_ema_orders_enabled BOOLEAN NOT NULL DEFAULT false;
