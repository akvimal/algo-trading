-- Dhan counts an MCX order's quantity in lots, while this app holds positions in units (lots x lot size). Each real order
-- records the multiplier it was sent with, so what Dhan reports as filled converts back the same way. quantity and
-- filled_quantity stay in units. 1 for NSE. Additive and safe to re-run; also appended to init/02-execution.sql.
--
-- Run BEFORE deploying execution code that reads the column:
--   scripts/migrate.sh apply

ALTER TABLE execution.broker_orders ADD COLUMN IF NOT EXISTS quantity_multiplier INTEGER NOT NULL DEFAULT 1 CHECK (quantity_multiplier > 0);
