# Phase 3: review

## Build (watcher)
- Outcome scorer: follow every setup, taken or skipped, on 1min candles until stop, target or square-off time. If one candle touches both, count the stop. Apply stop and target moves only from the time they were made.
- Store outcome, result in R, best and worst excursion. New migration, init SQL, ORM.
- `GET /journal/review?from&to&rules_version` (admin or read key): totals by grade, session phase, skip reason, zone timeframe and test number. Setup results and actual paper fills reported separately.
- Importer for past Excel rows. Ask for the files and column layout before writing it; mark those rows `imported`.

## Tests
Same-candle stop and target; trailed stop; skipped setup; square-off; no candles (outcome unknown, not a loss).

## Done when
Tests pass and the review matches a hand check of three setups.
