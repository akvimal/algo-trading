-- The MCX watch's switch (journal only), set from the web app (More > Setup watcher). Safe to re-run; the same statements are in
-- infra/postgres/init/06-watcher.sql for fresh installs.

ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_enabled BOOLEAN NOT NULL DEFAULT false;
