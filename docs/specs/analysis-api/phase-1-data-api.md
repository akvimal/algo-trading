# Phase 1: data API

## Read first
`systems/web/frontend/src/watcher/{blocks,structure,oi,engine,types}.ts`, `systems/market-data/backend/app/{auth.py,data_access.py}`, `api/routes/{candles,options}.py`.

## Build
1. `market-data/backend/app/domain/analysis.py`: port `findSwings` to pure Python with the same swing size the browser watcher uses (read it from the TS source), and find order blocks by the rule below.
2. `GET /analysis/snapshot?exchange&symbol&as_of` in `api/routes/analysis.py`, read key only. NIFTY and BANKNIFTY; other symbols return 422.
3. Response (facts only, no trade suggestion):
   - `symbol`, `as_of`, `phase`, `price`
   - `zones[]`: `tf` (1min, 3min, 15min), `kind`, `low`, `high`, `origin_at`, `status`, `tests`
   - `swings[]` for 1min, 3min, 15min; previous day high, low, close
   - `oi`: `shift_5m`, `shift_15m`, `age_seconds`
   - `candles`: recent closed 1min candles
   - `nearest_expiry`, `is_expiry_day`
   - `warnings[]`: stale data, missing OI, market closed
4. `phase`: `gap` (09:15-09:30), `reversal` (09:30-10:30), `normal` (10:30-14:00), `late` (after 14:00). A label only.
5. Read key check in `market-data/backend/app/auth.py`; data is fetched for `ANALYSIS_KEY_USER_ID` under the existing own-keys policy.

## Order block rule (differs from `blocks.ts`)
- The origin is the last opposite-colour candle before a move. The move is every candle after it until one of the origin's colour; dojis are part of the move.
- A close in the move is beyond the latest swing on the other side known by then. An earlier candle may already have closed beyond that swing.
- The move leaves a fair value gap: the candles either side of one of its candles do not overlap. There is no minimum gap size and no candle size test.
- The zone is the origin candle's low to high. It is known once the breaking candle and the candle completing the gap have both closed.

## Zone life (differs from `blocks.ts`)
- A zone stays live until a 1min candle closes beyond its far edge. A rejection or a price leaving the zone does not end it, and there is no candle-count expiry. This applies to 1min, 3min and 15min zones.
- A test starts when a 1min candle touches the zone and the candle before it did not. `tests` counts them.
- How far back zones are searched is a named setting.

## No look-ahead
With `as_of`, use only candles closed at or before it, swings already confirmed by it (`knownAt`), and OI recorded at or before it.

## Tests
- Fixture candles give the same swings as the TS function (take expected values from a run of the TS code).
- BANKNIFTY 1min candles of 22 Dec 2026 give the supply zones read off the chart, with origins 09:34, 11:06, 11:14 and 11:34.
- A zone tested three times stays live and reports 3; a 1min close beyond the far edge ends it.
- Adding candles after `as_of` does not change the response.
- Missing or wrong key is 401; the key is refused on write routes.

## Done when
`pytest -q` passes in market-data and a BANKNIFTY snapshot for a past time comes back on the local stack. Tell me which candle times to check on the chart.
