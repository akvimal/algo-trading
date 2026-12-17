# watcher

A log-only setup watcher for BTCUSD and ETHUSD. It places no orders: it has no order code, and holds no broker
or internal-service secret.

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

## Run

    scripts/migrate.sh apply                              # existing database: applies 070
    docker compose --profile watcher up -d --build watcher-backend market-data-backend web-frontend

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to be told when data stops arriving for 5 minutes.

## Limits

- Nothing alerts if the whole watcher process is down; Docker restarts it, and the screen shows "Not responding".
- OI needs about 15 minutes of readings after `market-data` restarts; until then setups are blocked unless the OI
  rule is off.
- Setups are not followed to their stop or target.

## VPS

Caddy (the `edge-caddy` repo) serves it on port 8005. Reload Caddy after pulling that repo, then:

    DC="docker compose --profile execution --profile watcher -f docker-compose.yml -f docker-compose.prod.yml"
    $DC up -d --build watcher-backend
