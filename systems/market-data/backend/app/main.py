from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.secure_config import cors_origins, enforce_secure_config
from app.api.routes import (
    ai_models,
    ai_read,
    analysis,
    calendar,
    candles,
    custom_screens,
    delta,
    dhan,
    equity_screener,
    health,
    holidays,
    ideas,
    instruments,
    jobs,
    news,
    notifications,
    oi_buildup,
    oi_swing,
    options,
    order_blocks,
    market_brief,
    premarket,
    price_alerts,
    stock_plans,
    zone_scan,
    zone_watches,
    quotes,
    quotes_ws,
    regime,
)
from app.providers.delta_feed import start_feed as start_delta_feed
from app.providers.dhan import load_persisted_credentials
from app.scheduler import start_scheduler

# Refuses to start with placeholder secrets / wildcard CORS when
# REQUIRE_SECURE_CONFIG=true (see app/secure_config.py).
enforce_secure_config()

app = FastAPI(title="market-data")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(quotes.router)
app.include_router(quotes_ws.router)
app.include_router(instruments.router)
app.include_router(candles.router)
app.include_router(order_blocks.router)
app.include_router(regime.router)
app.include_router(price_alerts.router)
app.include_router(zone_watches.router)
app.include_router(ideas.router)
app.include_router(notifications.router)
app.include_router(dhan.router)
app.include_router(delta.router)
app.include_router(options.router)
app.include_router(oi_buildup.router)
app.include_router(jobs.router)
app.include_router(holidays.router)
app.include_router(equity_screener.router)
app.include_router(custom_screens.router)
app.include_router(news.router)
app.include_router(ai_read.router)
app.include_router(ai_models.router)
app.include_router(calendar.router)
app.include_router(zone_scan.router)
app.include_router(stock_plans.router)
app.include_router(oi_swing.router)
app.include_router(market_brief.router)
app.include_router(premarket.router)
app.include_router(analysis.router)


@app.on_event("startup")
def _startup() -> None:
    load_persisted_credentials()
    start_scheduler()
    # Dhan's live feed is no longer auto-started on boot - its
    # reconnect-on-every-restart behavior was hammering Dhan's own
    # account-wide rate limit (keyed by DHAN_CLIENT_ID, shared with the
    # REST quote API - a 429 block here also broke plain LTP calls,
    # reproduced live) every time this service gets rebuilt/restarted,
    # which happens often during normal development. Still available via
    # POST /dhan/feed/subscribe if a live tick feed is actually needed for
    # a session - that's a deliberate, one-off opt-in now instead of an
    # unconditional one on every boot.
    start_delta_feed()
