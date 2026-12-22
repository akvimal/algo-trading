# Phase 2: scheduled watch job, journal, paper orders

## Read first
`systems/watcher/backend/app/{runner,rules,market,db,main}.py`; execution `domain/position_manager.py` (`open_manual_position`, `_today_realized_pnl`), `domain/option_position_manager.py` (`open_manual_option_group`, spot stop and target), `domain/pending_orders.py` (opening without a user token).

## Job (watcher)
- New module beside `runner.py`; leave the BTC/ETH loop as it is. Same heartbeat, watchdog and stall alert approach.
- On each closed 1min candle, NSE trading days only: read the phase 1 snapshot, judge NIFTY and BANKNIFTY, journal the result.
- Entries 09:17 to 14:00 IST. Open trades are managed until they close.
- The rules are pure functions with no requests, database or clock, so phase 3 can replay them.

## Rules: profile `nse-3m-1m-v1`
Decided by the user:
- 1min and 3min order blocks are trade zones; 15min data supplies zones and levels. A closed 1min candle triggers. The 15min trend is not used. 15min data only supplies zones and levels.
- Supply zone: short. Demand zone: long.
- Stop just beyond the swing of the current test, not beyond the whole zone.
- A zone stays live until a 1min candle closes beyond its far edge. Each new test can trigger, up to 3 entries or skipped setups per zone, and only after the earlier trade from that zone has closed.
- Target: the next support or resistance beyond the nearest minor swing. Reward to risk from live price must be at least 2, otherwise journal as skipped.
- At 1R, stop to entry; then trail beyond each new 1min swing, never loosening. At about 80% of the way to the target, move the target to the next level.
- OI is recorded, not required. Time stop: alert only.
- No option buy on that index's expiry day.
- One lot, ATM naked option: long buys a call, short buys a put.

Assumed here, keep them as named settings and list them in your plan:
- Trigger: the 1min candle touches the zone, then closes outside its near edge in the trade direction.
- Stop buffer: 0.5 x ATR(14) on 1min, as in `rules.py`.
- Minor swing size: the value the browser watcher uses.
- Test counting as defined in phase 1.
- At most 1 open trade per symbol and 4 entries a day.

A rule change means a new profile version. Nothing changes this one in place.

## Journal
- Migration `072-watch-journal.sql`, init SQL, ORM: `watcher.journal_checks` and `watcher.journal_setups` (user, exchange, symbol, rules version, verdict, reason, zone timeframe, test number, snapshot JSON, entry, stop, target, status, order id, stop and target move history).
- Read-only routes: `GET /journal/checks?date&symbol`, `GET /journal/setups?date`, `GET /journal/export.xlsx`. Admin login or read key.
- Telegram alert on entry, exit, stop move and job failure, using the existing sender.

## Paper orders (execution)
- `api/routes/agent_orders.py`: open, move stop and target, close, list. Authorised only by `WATCH_ORDER_SECRET`, held by watcher and execution. Do not give watcher `INTERNAL_SERVICE_SECRET`. Do not route these paths through the public proxy.
- Orders belong to `WATCH_USER_ID`. Body carries a unique `client_ref`; a repeat returns the first order.
- Open and attach stop and target as one operation. If the stop cannot be attached, do not leave the trade open.
- Add a `paper_only` parameter to `open_manual_position` so the live branch is never entered. Option groups have no live path today; add a test that keeps it that way.
- Migration `073-agent-orders.sql`: `source` and `client_ref` on positions and option groups. Exclude `source='agent'` from `_today_realized_pnl`.
- These routes never touch a position they did not create, or any live position.
- `WATCH_ORDERS_ENABLED` defaults to false: the job journals setups and places nothing until the user turns it on.

## Read access
Accept the read key on execution `GET /positions`, `GET /positions/{id}/events`, `GET /option-groups` and `GET /study-notes`.

## Tests
Each rule, both directions; second and third test trigger, fourth does not; restart places no duplicate order; holiday, after 14:00 and expiry day place nothing; stale data places nothing; with live trading on, zero broker calls (mock that fails if called); order secret refused elsewhere and read key refused on order routes.

## Done when
watcher and execution tests pass and a replayed day produces journal rows on the local stack with orders off.

## As built
- A trade needs test 1 or later; the stay still going on when a zone is confirmed does not count.
- "The swing of the current test" is the extreme of the unbroken run of 1min candles touching the zone up to the trigger.
- Target levels: 3min and 15min swings, 15min zone edges, previous day high, low and close. Time stop: 30 minutes.
- Several zones on one candle: 3min before 1min, then the nearer stop.
- `open_manual_option_group` closes opposite trades of the same account, so agent and manual trades now conflict only with
  their own kind, and `WATCH_USER_ID` should still be a separate paper-only account.
- The snapshot gained `ltp` (live requests only). A closed or holiday market is `phase: null`. An unknown expiry places nothing.
- The watcher needs the plain `ANALYSIS_KEY` as well as its hash. `/journal/checks` keep the snapshot without its candles.
- `/agent/orders` also refuses any request carrying `X-Forwarded-For`, since the proxy config lives in another repository.
- The trigger candle is configurable (1, 3 or 5 minutes), added at the user's request. 1 is the profile as
  written; the others journal under their own version name.
- At the user's request `WATCH_ORDERS_ENABLED` and the interval are not environment variables: they are switches in the web
  app (More > Setup watcher, admin only, `watcher.settings`), with paper orders off by default.
