-- A per-user switch for the reminders to review closed manual trades (on unless turned off).
ALTER TABLE execution.settings ADD COLUMN IF NOT EXISTS review_reminders boolean NOT NULL DEFAULT true;
