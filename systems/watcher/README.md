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
