import logging

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.secure_config import cors_origins, enforce_secure_config
from app.api.routes import accounts, agent_orders, checklist, discipline, equity_history, health, inbox, internal, live_eligibility, option_groups, pending_orders, performance, positions, spread_bot, study_notes, trade_images, trade_review
from app.api.routes import settings as settings_routes
from app.auth import get_current_user
from app.consumers.orders_consumer import start_background as start_consumer
from app.scheduler import start_scheduler

logging.basicConfig(level=logging.INFO)

# Refuses to start with placeholder secrets / wildcard CORS when
# REQUIRE_SECURE_CONFIG=true (see app/secure_config.py).
enforce_secure_config()

app = FastAPI(title="execution")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

# health stays open (liveness probe) - every other router requires a valid
# bearer token, enforced once here rather than per-route. This is Phase 2
# of the manual-trading SaaS (see docs/architecture.md) - execution-frontend
# and manual-trading-frontend don't send a token yet (Phase 4), so their
# calls to these routers 401 until then; that's the known, accepted cost
# of this phase actually enforcing tenant isolation.
_auth_dep = [Depends(get_current_user)]
app.include_router(health.router)
# Shared-secret protected (see internal.py's own _require_internal_secret),
# NOT the app-wide user-JWT dependency below - market-data (relaying Dhan's
# order-update postback) has no user bearer token to forward here.
app.include_router(internal.router)
# Its own shared secret too (WATCH_ORDER_SECRET): the watch job has no user token, and must not hold the internal secret.
app.include_router(agent_orders.router)
app.include_router(positions.router, dependencies=_auth_dep)
app.include_router(option_groups.router, dependencies=_auth_dep)
app.include_router(settings_routes.router, dependencies=_auth_dep)
app.include_router(accounts.router, dependencies=_auth_dep)
app.include_router(equity_history.router, dependencies=_auth_dep)
app.include_router(performance.router, dependencies=_auth_dep)
app.include_router(discipline.router, dependencies=_auth_dep)
app.include_router(trade_review.router, dependencies=_auth_dep)
app.include_router(inbox.router, dependencies=_auth_dep)
app.include_router(live_eligibility.router, dependencies=_auth_dep)
app.include_router(pending_orders.router, dependencies=_auth_dep)
app.include_router(spread_bot.router, dependencies=_auth_dep)
app.include_router(checklist.router, dependencies=_auth_dep)
app.include_router(trade_images.router, dependencies=_auth_dep)
app.include_router(study_notes.router, dependencies=_auth_dep)

_consumer_stop_event = None


@app.on_event("startup")
def _startup() -> None:
    global _consumer_stop_event
    start_scheduler()
    _consumer_stop_event = start_consumer()


@app.on_event("shutdown")
def _shutdown() -> None:
    if _consumer_stop_event is not None:
        _consumer_stop_event.set()
