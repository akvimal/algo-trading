-- source and client_ref on positions and option groups, for the NSE watch job's paper orders (execution app/api/routes/
-- agent_orders.py). Safe to re-run. The same statements are in infra/postgres/init/02-execution.sql for fresh installs.

ALTER TABLE execution.positions ADD COLUMN IF NOT EXISTS source TEXT;
ALTER TABLE execution.positions ADD COLUMN IF NOT EXISTS client_ref TEXT;
ALTER TABLE execution.option_position_groups ADD COLUMN IF NOT EXISTS source TEXT;
ALTER TABLE execution.option_position_groups ADD COLUMN IF NOT EXISTS client_ref TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS positions_client_ref ON execution.positions (client_ref) WHERE client_ref IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS option_position_groups_client_ref ON execution.option_position_groups (client_ref) WHERE client_ref IS NOT NULL;
