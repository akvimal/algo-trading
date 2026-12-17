# Setup watcher: how to set it up and use it

A log-only watcher for BTCUSD and ETHUSD. It places no orders. It runs on the server with the browser closed, and
reads `market-data` for structure, order blocks and open interest at each entry candle. Code: `systems/watcher`.

## Run locally

Start Docker Desktop, then from the repo root (Git Bash):

```bash
docker compose --profile execution --profile watcher up -d --build
scripts/migrate.sh status      # what is pending
scripts/migrate.sh apply       # type yes; applies everything pending, including 070
```

Open `http://localhost:8095/more/watcher` and sign in as an admin.

Stop: `docker compose --profile execution --profile watcher stop`

## Deploy on the VPS (first time)

1. The `edge-caddy` repo must serve port 8005: pull request https://github.com/akvimal/edge-caddy/pull/1 (merge it).
2. Allow TCP 8005 in the VPS firewall or provider panel.
3. On the VPS:

```bash
cd /root/apps/edge-caddy
git pull
docker compose up -d           # recreates Caddy: every site behind it drops for a few seconds
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile

cd ~/apps/algo-trading
docker compose exec -T postgres sh -c 'pg_dump -U $POSTGRES_USER $POSTGRES_DB' | gzip > ~/algo-backup-$(date +%F-%H%M).sql.gz
git pull origin prod
scripts/migrate.sh status      # if 070 is pending: scripts/migrate.sh apply
DC="docker compose --profile execution --profile watcher -f docker-compose.yml -f docker-compose.prod.yml"
$DC up -d --build watcher-backend
$DC ps watcher-backend
$DC logs --since 5m watcher-backend | tail -20
```

The web app must be a build that includes the watcher page:
`$DC build --no-cache web-frontend && $DC up -d web-frontend`

## Later updates on the VPS

```bash
cd ~/apps/algo-trading
git pull origin prod
DC="docker compose --profile execution --profile watcher -f docker-compose.yml -f docker-compose.prod.yml"
$DC build --no-cache watcher-backend && $DC up -d watcher-backend
```

## Settings (More > Setup watcher, admin only)

There is one shared watcher. It starts watching as soon as its table exists. Changes apply from the next candle.

| Setting | Default | What it does |
|---|---|---|
| BTCUSD / ETHUSD | both | Which symbols it watches |
| Entry interval | 3m | How often it checks, on each candle close |
| Structure interval | 15m | Sets the trend and order blocks; not shorter than the entry interval |
| Open interest | Must agree | Or "Must not oppose", or "Ignore" |
| OI window | 15m | Which OI shift it reads, 5m or 15m |
| Swing size (candles) | 5 | How large a swing must be to count in the structure |
| Order block lookback | 20 | How far back it looks when finding a zone |
| Minimum reward to risk | 1.5 | Setups below this are logged as blocked |
| From / To (India time) | empty | Empty means all day; set both or neither |

**Stop** and **Start** are at the top of the page.

## Telegram alert

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`, then run the `up -d` command again. It sends one message
when data stops for 5 minutes and one when it returns.

## Rules it applies

- Structure trending up: longs at demand zones only. Down: shorts at supply zones only. Ranging: nothing.
- The last closed entry candle must touch the zone and reject it.
- Stop: beyond the zone (or the candle), plus half an ATR. Target: the furthest price since the zone formed.
- Reward to risk and open interest must pass.
- Each zone gives at most one setup. Old candles are never replayed.

The rules are untested. On 14-16 December 2026 data with OI ignored, the first three BTCUSD shorts would have hit
their stops. Judge them from the log before letting anything place orders.

## Troubleshooting

| What you see | Check |
|---|---|
| No "Setup watcher" link | Signed in as admin? Sign out and in. Otherwise rebuild `web-frontend` with `--no-cache` |
| Connection error on the page | `watcher-backend` running? On the VPS: port 8005 in `edge-caddy` and the firewall |
| "Not responding" | `$DC logs watcher-backend` |
| "no recent OI reading" | Normal for about 15 minutes after `market-data` restarts |
| Nothing in Setups | Normal for hours; the Log says why each candle gave none |

## Not built yet

- No alert if the whole watcher process dies (Docker restarts it; the page shows "Not responding").
- Setups are not followed to their stop or target.
