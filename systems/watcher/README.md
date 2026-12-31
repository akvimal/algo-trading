# watcher

A log-only setup watcher for BTCUSD and ETHUSD, and the NSE watch job for NIFTY and BANKNIFTY (below). The service
never calls a broker and holds no broker or internal-service secret. The only orders it can cause are the NSE job's paper
trades in `execution`, off by default.

At each entry candle close (3m by default) it reads from `market-data` over HTTP:

- structure and order blocks on the higher interval (15m by default), `GET /order-blocks`
- the latest recorded OI shift, `GET /options/sentiment-history`

and applies `backend/app/rules.py`: with the structure trend, a candle rejects an order block, reward to risk
is high enough, and OI agrees. Each zone produces at most one setup. Only the latest closed candle is judged,
so restarts and outages replay nothing.

Storage is the `watcher` Postgres schema (migration 070). The API is admin-only: `GET /status`, `PUT /running`
(the stop button), `PUT /config`, `GET /setups`, `GET /observations`. The web app shows it under
More > Setup watcher.

## Browser watcher

A second watcher, with stricter 3m rules, runs inside the web app (`systems/web/frontend/src/watcher`). It is meant
to replace the server loop above once its alerts have been checked against the chart; until then both exist.

- Runs in a Web Worker while an admin has the app open, signed in and online. One tab only (Web Locks). Start and
  stop it under More > Setup watcher; the switch is per browser.
- Woken by Delta's public price stream; candles and option data come from `market-data`.
- Candles it did not see live are logged as `missed` and never announced.
- This service only stores what it sends (`/browser/*`, migration 071), sends the Telegram messages and exports
  `export.xlsx`. No orders yet, and no order code.
- Replay stored candles from `systems/web/frontend`: `npx vite-node scripts/watcher-replay.ts -- --from YYYY-MM-DD`.
  Option data has no usable history, so a replay runs without OI and option-chain levels.

Apply 071 with `scripts/migrate.sh apply`, then rebuild `watcher-backend` and `web-frontend`.

## NSE watch job

`app/nse_job.py`, rules profile `nse-3m-1m-v1` (`app/nse_rules.py`, pure functions; spec
`docs/specs/analysis-api/phase-2-watch-job.md`). On each closed 1min candle it reads `GET /analysis/snapshot`, judges both
indices and journals the result (`watcher.journal_checks`, `watcher.journal_setups`; migration 072). It runs only when
`ANALYSIS_KEY` is set.

The switches are in the web app, More > Setup watcher, and apply from the next candle: **Judge new candles**, **Paper
orders** (off by default) and **Trigger candle** (migration 074). Open trades are managed whatever they are set to.

With paper orders on it also places ATM option paper trades (sized as below) through `execution`'s
`/agent/orders` (migration 073), moves stop and target, and alerts on Telegram. Needs `WATCH_ORDER_SECRET` in both services
and `WATCH_USER_ID`, a separate account used for nothing else.

Read it (admin login or `X-Analysis-Key`): `GET /journal/checks?date&symbol`, `GET /journal/setups?date`,
`GET /journal/export.xlsx`.

Replay a past day (journals only; never orders or alerts):

    docker compose --profile watcher exec watcher-backend python -m app.nse_replay 2026-12-22

The trigger candle is 1, 3 or 5 minutes (default 1). Zones, swings, ATR, test counting
and trade management stay on 1min. Anything but 1 is journaled as `nse-3m-1m-v1+<n>min-trigger`, so results are not mixed.

A candle already journaled is not judged again. A replay has no expiry date and no recorded live price.

## Run

    scripts/migrate.sh apply                              # existing database: applies 070
    docker compose --profile watcher up -d --build watcher-backend market-data-backend web-frontend

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to be told when data stops arriving for 5 minutes.

## Limits

- Nothing alerts if the whole watcher process is down; Docker restarts it, and the screen shows "Not responding".
- OI needs about 15 minutes of readings after `market-data` restarts; until then setups are blocked unless the OI
  rule is off.
- BTC/ETH setups are not followed to their stop or target.

## VPS

Caddy (the `edge-caddy` repo) serves it on port 8005. Reload Caddy after pulling that repo, then:

    DC="docker compose --profile execution --profile watcher -f docker-compose.yml -f docker-compose.prod.yml"
    $DC up -d --build watcher-backend

## MCX watch (journal only)

The same job also judges GOLDM and CRUDEOILM, under rules profile `mcx-15m-5m-v2` (`app/mcx_rules.py`): a 5min candle rejecting
a 5min or 15min order block, only with the 15min trend, with stops from the 5min ATR, entries from 09:15 to 23:00 and no
expiry-day skip. It writes to the same journal (`exchange = 'MCX'`) and
places no orders; a good setup is `not_placed`, "journal only". It is off until "Judge MCX candles" is switched on in the web
app (More > Setup watcher). The rules are untested on commodities.

    docker compose --profile watcher exec watcher-backend python -m app.nse_replay 2026-12-22 --exchange MCX

A replay reads today's front contract, so only the days since it became the front month are reliable.

## NIFTY EMA 14/20 crossover (`app/ema_rules.py`, `app/ema_job.py`)

Rules `nifty-ema-14-20-3m-v1`, the "trailing" exit of `docs/specs/analysis-api/findings-2026-12-22.md`: a closed 3m candle where
EMA 14 crosses EMA 20, entries 09:18 to 14:00, not on expiry day, one open trade, four a day, closed at 15:00. Initial stop beyond
the last 3m swing (else the last 5 candles' extreme) by 0.5 ATR; to the entry after 1R; then behind new 3m swings. No target; the
opposite cross is ignored.

With paper orders on it buys ATM options through `/agent/orders` in the `ema` book (`source='agent-ema'`), so it and the
zone watch never block or close each other. Trades, with the real option premiums, are in `watcher.ema_trades`
(`GET /journal/ema?date=`, and the Excel export). Switches: More > Setup watcher. Both are off by default.

The backtest's +4,237 points are before costs, assume exact fills and were chosen from several variants; this is a forward test.

**MCX (`mcx-ema-14-20-5m-v1`)**: the same crossover and stop on 5m candles of the near future for GOLDM and CRUDEOILM, entries
09:15 to 22:30, closed at 22:50 (the watch account squares off MCX at 23:00), its own two switches. Not backtested.

**Size.** Execution buys as many lots as keep the estimated loss at the stop (distance to the stop x the option's delta, never more than the premium) within 2% of the account's current balance, and the premium paid within its capital per trade. If one lot is already over 2%, no order is placed and the signal is journalled as rejected. Both books. It is an estimate: gaps and time decay can lose more.

**Telegram.** No message per trade. After each market's square-off (NSE 15:00, MCX 22:50) one summary lists that day's paper
orders, results and refusals (`app/summary.py`); a day with none sends nothing. A failing job or missing data is still reported at once.
