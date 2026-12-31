from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # market-data's first-ever DB dependency (it was in-memory-cache-only
    # by design otherwise, see its README/CLAUDE.md) - added specifically
    # for sentiment_history (app/adapters/db/models.py), a persisted log
    # of the sentiment badges' own OI-based reads plus the underlying's
    # spot price at that moment, so a past bullish/bearish read can later
    # be checked against what price actually did. Nothing else here uses
    # the DB - the instrument-master cache and everything else stays
    # exactly as in-memory as before.
    database_url: str = "postgresql+psycopg://algotrading:changeme@localhost:5433/algotrading"
    database_schema: str = "market_data"
    # Same cadence SentimentBadges.tsx/shell/index.html already poll GET
    # /options/sentiment at - see app/scheduler.py's _record_sentiment_history.
    sentiment_history_interval_minutes: int = 5

    timezone: str = "Asia/Kolkata"
    # Scheduled instrument-master resync, before market open.
    instrument_sync_hour: int = 8
    instrument_sync_minute: int = 0
    # OI-buildup EOD screener (see app/scheduler.py's _record_oi_eod_snapshot)
    # - once daily, shortly after NSE's 15:30 close (comfortably past it, so
    # the day's OI has settled) rather than a 5m/15m cadence like
    # sentiment_history above: this scans EVERY NSE F&O stock (~150-200,
    # vs. sentiment_history's fixed 6), so it deliberately runs once, not
    # continuously.
    # Morning pre-market bias report (app/scheduler.py's _record_premarket_report) - before the 09:00 pre-open,
    # after the US close is final and GIFT Nifty is trading.
    premarket_report_hour: int = 8
    premarket_report_minute: int = 45
    # 16:05 IST (moved from 15:40 on 2026-10-06): the strong-OI-buildup digest goes out when this scan finishes, and the scan runs
    # in IST now (the CronTriggers below carry timezone=; before that they fired on the container's UTC clock, 5h30m late).
    # The post-session Telegram summaries (app/domain/notification_jobs.py): NSE just after the 15:30 close, crypto late evening.
    session_summary_nse_hour: int = 15
    session_summary_nse_minute: int = 50
    session_summary_mcx_hour: int = 23  # MCX closes at 23:30, or 23:55 while the US is on summer time
    session_summary_mcx_minute: int = 58
    session_summary_crypto_hour: int = 23
    session_summary_crypto_minute: int = 30
    oi_eod_snapshot_hour: int = 16
    oi_eod_snapshot_minute: int = 5
    # EOD equity screener (momentum/trend + 52-week proximity, see
    # app/scheduler.py's _record_equity_screener_snapshot) - sequenced
    # AFTER the OI snapshot job above (15:40) rather than at the same
    # time, so the two don't compete for Dhan's shared rate-limit budget
    # at once. Covers ALL NSE equities (~2000, vs. the OI job's ~210
    # F&O-only stocks) - a full sweep takes ~65-70 minutes at Dhan's 2s/
    # call candle throttle, comfortably finishing well before the next
    # trading day.
    # 16:30 IST, after the OI scan above (16:05, a ~10-15 minute run) so the two do not compete for Dhan's shared rate limit.
    equity_screener_snapshot_hour: int = 16
    equity_screener_snapshot_minute: int = 30
    # 17:30 IST: after the screener above has stored today's daily bars (a run of about half an hour from 16:30) - the zone scan only reads them.
    # The mover scan (app/domain/mover_scan.py): after the screener (16:30, about half an hour) has stored the day's bars.
    mover_scan_hour: int = 17
    mover_scan_minute: int = 20
    zone_scan_hour: int = 17
    zone_scan_minute: int = 30
    # 17:45 IST: after the zone scan above, which it reads (the shadow log of the 1-3 day OI swing idea; it also settles earlier nights' outcomes).
    oi_swing_shadow_hour: int = 17
    oi_swing_shadow_minute: int = 45
    # 09:45 IST, in market hours so the option quotes are live: the paper bear call spreads after a short build-up.
    oi_spread_shadow_hour: int = 9
    oi_spread_shadow_minute: int = 45

    dhan_client_id: str = ""
    dhan_access_token: str = ""
    # PUT /dhan/credentials persists here (a Docker-volume-backed file, not
    # a DB - matches this service's own "in-memory cache, cheap to rebuild"
    # design instead of adding one) so a UI-submitted token survives a
    # container restart - previously it lived only in the in-memory
    # _renewed_token slot (app/providers/dhan.py) and silently reverted to
    # this same dhan_access_token seed value on every restart, which is
    # exactly what caused a real outage (see docs/architecture.md). The
    # env var above is now only a first-boot seed for a brand new volume;
    # once anyone's used the UI once, this file is authoritative.
    dhan_credentials_file_path: str = "/data/dhan-credentials.json"
    # Dhan tokens are valid 24h - renewing at this cadence leaves comfortable
    # margin even if a run is briefly delayed. See app/providers/dhan.py's
    # renew_access_token / app/scheduler.py. 0 disables the scheduled+on-boot
    # renewal job entirely (no periodic run, no immediate run on startup) -
    # an escape hatch for a setup sharing one Dhan token across multiple
    # auto-renewing processes (they'd otherwise race and invalidate each
    # other's copy - confirmed live). dev and test each use their OWN
    # separate token instead (Dhan allows multiple concurrent active
    # tokens per account), so both stay at the default here - see
    # docs/architecture.md.
    # The platform Dhan token is renewed in a QUIET WINDOW, after MCX has closed (23:30, or 23:55 in US summer time) and before NSE/MCX open (09:00),
    # because Dhan's renewal replaces the token and both markets use it. dhan_token_renew_interval_hours is the youngest the token may be to be
    # renewed inside the window: with a 24 hour life, 6 gives two renewals a night and never more than ~18 hours of age (one a night would leave no margin:
    # each token would expire the moment the next window opens). Outside the window it is renewed only when it would run out before the next window.
    dhan_token_renew_interval_hours: int = 6
    dhan_renew_window_start: str = "00:00"  # IST, HH:MM
    dhan_renew_window_end: str = "08:30"  # IST, HH:MM
    # The platform's Dhan token comes from the operator's saved Settings keys in accounts (app/providers/platform_dhan.py): adopted when it
    # outlives the one in use, and a renewed token is written back there. False keeps the old, separate platform token.
    platform_dhan_from_accounts: bool = True
    platform_dhan_sync_minutes: int = 5

    # Own-keys data model (docs/redesign-rollout-plan.md, decision 1): when true, live
    # Dhan-backed market data (quotes, candles, option chains, order blocks, the
    # regime badge, sentiment, the quote WebSocket) is only served to a SIGNED-IN
    # user WITH their own saved Dhan keys, on their own rate budget, and never falls
    # back to the shared platform credential. Trusted internal services (they present
    # INTERNAL_SERVICE_SECRET) may still use the platform credential, or act on behalf
    # of one user. The platform credential otherwise serves only the scheduled
    # end-of-day jobs. Crypto (public Delta data) is unaffected. Off by default: flip it
    # when onboarding can collect keys. See app/data_access.py.
    require_own_dhan_keys: bool = False

    # Delta Exchange India (CRYPTO segment) - see app/providers/delta.py.
    # Every endpoint this provider calls is public (no api-key/secret
    # needed at all), unlike Dhan - see docs/architecture.md.
    delta_base_url: str = "https://api.india.delta.exchange"
    delta_ws_url: str = "wss://socket.india.delta.exchange"

    # Manual escape hatch for Dhan's own SEM_LOT_UNITS being confirmed wrong
    # for MCX commodities - every MCX FUTCOM row in a live download reports
    # SEM_LOT_UNITS=1 regardless of the real contract size (no alternate
    # Dhan field carries the correct value); a real executed GOLDM order
    # confirmed the true multiplier is 10, not 1. Values below are each
    # commodity's real trading-unit / quotation-unit ratio, confirmed via
    # MCX contract specs (groww.in/blog/lot-size-for-commodity, dhan.co/
    # commodities-lot-size, and others, 2026-08-14) - a mini/micro variant
    # is NOT automatically the same multiplier as its full-size sibling,
    # each pair must be checked independently:
    #   GOLD 1kg / GOLDM 100g, both quoted per 10g -> 100 / 10
    #   CRUDEOIL 100bbl / CRUDEOILM 10bbl, both quoted per barrel -> 100 / 10
    #   SILVER 30kg / SILVERM 5kg / SILVERMIC 1kg, all quoted per kg -> 30 / 5 / 1
    #   SILVER100 100g, quoted per 10g (same quotation unit as GOLD) -> 10
    #   NATURALGAS 1250mmBtu / NATGASMINI 250mmBtu, both quoted per mmBtu -> 1250 / 250
    # "underlying:qty" pairs, comma-separated - see app/providers/dhan.py's
    # _parse_lot_size_overrides/sync_instruments.
    mcx_lot_size_overrides: str = (
        "GOLD:100,GOLDM:10,CRUDEOIL:100,CRUDEOILM:10,"
        "SILVER:30,SILVERM:5,SILVERMIC:1,SILVER100:10,"
        "NATURALGAS:1250,NATGASMINI:250"
    )

    # BYO Dhan credentials (Phase 3 of the manual-trading SaaS, see
    # docs/architecture.md) - jwt_secret verifies the same bearer tokens
    # systems/accounts issues (must match its own JWT_SECRET exactly),
    # used ONLY to optionally identify a caller (app/auth.py's
    # get_optional_user_id never raises - most routes here still serve
    # unauthenticated callers on the platform-default Dhan credential
    # exactly as before this phase). internal_service_secret/
    # accounts_base_url are for the outbound call to accounts' own
    # internal, decrypted-credential-returning route (see
    # app/adapters/accounts_client.py) - must match accounts' identical
    # INTERNAL_SERVICE_SECRET.
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    internal_service_secret: str = "change-me-in-production"
    accounts_base_url: str = "http://accounts-backend:8000"

    # The read-only analysis key (header X-Analysis-Key, GET /analysis/snapshot only; app/auth.py). Only the key's SHA-256 (hex) is
    # configured here, and the user whose Dhan keys its data is fetched with. Either one empty = off.
    analysis_key_sha256: str = ""
    analysis_key_user_id: str = ""
    # How many trading days of 1min candles the snapshot searches for order-block zones.
    analysis_zone_lookback_days: int = 5

    # Live-broker-adapter P0 (see docs/architecture.md) - order-placement
    # routes require a real logged-in user (app/auth.py's require_user_id,
    # unlike the optional-auth quote/candle/option-chain routes above) and
    # strictly their OWN BYO Dhan credentials (never the platform-default
    # fallback - see accounts_client.get_user_dhan_credentials_strict).
    # dhan_postback_secret is a shared-secret PATH segment for Dhan's own
    # order-update postback (Dhan doesn't cryptographically sign postback
    # requests, so this is the only thing keeping the URL from being
    # spoofable by anyone who guesses it) - register
    # https://<this-host>/dhan/order-update/<dhan_postback_secret> with
    # Dhan as the postback URL, never the bare /dhan/order-update path.
    # execution_base_url is where the validated postback gets relayed to -
    # market-data holds no order state of its own (see broker_orders'
    # own "each system owns its own schema" placement in execution).
    dhan_postback_secret: str = "change-me-in-production"
    execution_base_url: str = "http://execution-backend:8000"

    # Standalone price alerts (see app/domain/price_alerts.py + scheduler).
    # A single Telegram bot + chat receives every fired alert. Create a bot
    # via @BotFather for the token; get your chat id from
    # https://api.telegram.org/bot<token>/getUpdates after messaging it.
    # Both blank -> alerts still evaluate and get marked triggered, but
    # nothing is sent (app/domain/notify.py logs a warning once).
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    # A SEPARATE bot for publishing notes as ideas to a channel/group (app/domain/ideas.py), so followers of ideas never share a bot
    # with anyone's private alerts. The destination chat is set in the app, not here. The disclaimer appended to every idea defaults
    # to a general "not advice" notice; override it with IDEAS_DISCLAIMER (have counsel review it before the audience widens) and
    # add a registration line (e.g. a SEBI registration number) with IDEAS_REGISTRATION_LINE.
    telegram_ideas_bot_token: str = ""
    ideas_disclaimer: str = ""
    ideas_registration_line: str = ""
    # How often the scheduler polls the LTP for every active alert.
    price_alert_check_interval_seconds: int = 60
    # Zones armed on a chart (app/domain/zone_watch.py): the price against each zone this often, the closed candles every minute, and the list of
    # a person's zones goes out each morning.
    zone_watch_check_interval_seconds: int = 20
    zone_morning_hour: int = 8
    zone_morning_minute: int = 50

    # OpenRouter (openrouter.ai) - turns the raw RSS headlines (see
    # app/providers/news.py) into an AI trend-relevance digest (bias +
    # filtered/scored articles) for the Live Chart's News tab. Blank ->
    # get_news() falls back to plain unscored headlines rather than
    # failing the whole tab (see that module's _analyze_via_ai).
    openrouter_api_key: str = ""
    openrouter_model: str = "google/gemini-2.5-flash-lite"
    # Model for the on-demand OI-strip AI read (GET /ai-read), separate from the
    # news digest's cheap one since it only runs when the user clicks.
    openrouter_read_model: str = "openai/gpt-6-luna-pro"
    # Whether the MCX / crypto / NSE-pulse briefs ask the model for their AI read by themselves (when a page opens on a cold cache, which is every restart).
    # Off, the brief shows its rule-based read at once and the AI read waits for the person's Refresh (so a rebuilt dev stack spends nothing).
    ai_on_load: bool = True

    # Live LTP push layer (2026-09-16, Phase 1 of the SaaS scaling work -
    # see docs/architecture.md) - the shared quote cache + pub/sub channel
    # app/providers/dhan_feed.py publishes to and app/api/routes/quotes_ws.py
    # fans out from. Same Redis container every other system already uses
    # (execution's REDIS_URL, signal-engine's), just this service's first
    # time actually depending on it.
    redis_url: str = "redis://localhost:6379/0"

    # Browser origins allowed by CORS, comma-separated. "*" (the default) is
    # for local dev only; docker-compose.prod.yml sets the real origins. See
    # app/secure_config.py.
    cors_allow_origins: str = "*"
    # When true the service refuses to start with placeholder secrets or
    # wildcard CORS (set by docker-compose.prod.yml). Off by default.
    require_secure_config: bool = False


settings = Settings()
