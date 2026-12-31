-- The day whose end-of-session Telegram summary has been sent, per market, so a restart does not send it again.
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS nse_summary_day date;
ALTER TABLE watcher.settings ADD COLUMN IF NOT EXISTS mcx_summary_day date;
