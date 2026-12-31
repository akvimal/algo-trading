-- The NSE watch job's switches, set from the web app (More > Setup watcher). Safe to re-run; the same statements are in
-- infra/postgres/init/06-watcher.sql for fresh installs.

ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_enabled BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_orders_enabled BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_interval_minutes SMALLINT NOT NULL DEFAULT 1 CHECK (nse_interval_minutes IN (1, 3, 5));
