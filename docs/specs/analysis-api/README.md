# Spec: server-side NSE watch and a read-only data API

The NSE watch runs as a scheduled job on the server. The new outside API only exposes data: no route reachable with the data key can write, and nothing outside the server can place an order.

Run the phases in order, one Claude Code session and one branch each:

1. `phase-1-data-api.md` - market snapshot and read key
2. `phase-2-watch-job.md` - the job, its journal and paper orders
3. `phase-3-review.md` - outcomes

## Decisions already made
- Order block: the candle before a large imbalance candle that broke the previous counter swing, as in `systems/web/frontend/src/watcher/blocks.ts`. Not the rule in market-data `order_blocks.py`.
- OI readings stay at 5 minutes.
- NIFTY and BANKNIFTY first. Name fields so MCX and crypto can be added later.
- The job places paper orders only.

## Hard rules (all phases)
- No code path added here may call the broker. No new import of `live_broker` and no call to `submit_live_order`.
- Existing endpoints keep their behaviour. The browser watcher and the BTC/ETH server watcher keep working.
- Follow `CLAUDE.md`: no imports between `systems/*`; schema changes go in both `infra/postgres/init` and a new migration with its `markers.txt` line.
- Never print or commit secrets. Add new variable names to `.env.example` and both compose files.
- Do not deploy, do not run migrations on the VPS, do not push. Stop after each phase and report.
- If the code contradicts this spec, stop and say so instead of working around it.

## Read key
- Header `X-Analysis-Key`, an opaque random string. It grants `GET` only.
- Services that accept it read `ANALYSIS_KEY_SHA256` and `ANALYSIS_KEY_USER_ID` from the environment. Compare hashes with `hmac.compare_digest`. Unset means off.
- Every other route keeps rejecting it.
