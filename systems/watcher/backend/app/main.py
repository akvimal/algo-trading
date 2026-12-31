"""Status, log, settings and the stop button. Admin only: there is one shared
watcher. There is no order route, and no order code anywhere in this service."""

import logging
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta, timezone
from typing import Literal, Optional

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, model_validator

from app import browser, db, ema_job, ema_rules, journal, nse_job, runner
from app.config import settings

logging.basicConfig(level=logging.INFO)


def check_config() -> None:
    """On the VPS (REQUIRE_SECURE_CONFIG) an admin token must not be forgeable."""
    secret = settings.jwt_secret.strip()
    weak = len(secret) < 16 or "change-me" in secret.lower()
    if settings.require_secure_config and (weak or "*" in settings.cors_allow_origins):
        raise RuntimeError("refusing to start: set a real JWT secret and CORS_ALLOW_ORIGINS")


check_config()
_bearer = HTTPBearer(auto_error=False)
ALIVE_WITHIN = timedelta(seconds=60)


def require_admin(credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)) -> None:
    if credentials is None:
        raise HTTPException(401, "not authenticated")
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid or expired token")
    if payload.get("is_admin") is not True:
        raise HTTPException(403, "admin access required")


def require_journal_reader(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer), x_analysis_key: Optional[str] = Header(default=None)
) -> None:
    """An admin login, or the read-only analysis key. Only the GET /journal routes use this."""
    if credentials is None and journal.key_matches(x_analysis_key, settings.analysis_key_sha256):
        return
    require_admin(credentials)


class Config(BaseModel):
    symbols: list[Literal["BTCUSD", "ETHUSD"]] = Field(min_length=1)
    entry_interval: Literal["1min", "3min", "5min", "15min"]
    structure_interval: Literal["5min", "15min", "30min", "60min"]
    swing_lookback: int = Field(ge=2, le=20)
    ob_lookback: int = Field(ge=5, le=100)
    min_risk_reward: float = Field(ge=0.5, le=10)
    oi_rule: Literal["agree", "not_oppose", "off"]
    oi_window: Literal["5m", "15m"]
    window_from: Optional[time] = None
    window_to: Optional[time] = None

    @model_validator(mode="after")
    def check(self):
        if runner.MINUTES[self.structure_interval] < runner.MINUTES[self.entry_interval]:
            raise ValueError("the structure interval cannot be shorter than the entry interval")
        if (self.window_from is None) != (self.window_to is None):
            raise ValueError("set both ends of the time window, or neither")
        return self


class NseSwitches(BaseModel):
    enabled: bool
    orders_enabled: bool
    interval_minutes: Literal[1, 3, 5]


class McxSwitches(BaseModel):
    enabled: bool


class EmaSwitches(BaseModel):
    enabled: bool
    orders_enabled: bool


def _ema_status(cfg, profile: ema_rules.Profile) -> dict:
    """The EMA crossovers run in the NSE job's loop and need the same server settings."""
    nse = _nse_status(cfg)
    enabled, orders_on = ema_job.switches(cfg, profile)
    return {"enabled": enabled, "orders_enabled": orders_on,
            **{k: nse[k] for k in ("configured", "orders_configured", "alive", "heartbeat_at")}}


def _mcx_status(cfg) -> dict:
    """MCX runs in the NSE job's loop, so it shares its heartbeat. It has no orders."""
    nse = _nse_status(cfg)
    return {"enabled": cfg.mcx_enabled,
            **{k: nse[k] for k in ("configured", "alive", "heartbeat_at")}}


def _nse_status(cfg) -> dict:
    beat = cfg.nse_heartbeat_at
    return {
        "enabled": cfg.nse_enabled,
        "orders_enabled": cfg.nse_orders_enabled,
        "interval_minutes": cfg.nse_interval_minutes,
        # What the server's .env provides; the switches above do nothing without it.
        "configured": bool(settings.analysis_key),
        "orders_configured": bool(settings.watch_order_secret and settings.watch_user_id),
        "alive": beat is not None and datetime.now(timezone.utc) - db.aware(beat) <= ALIVE_WITHIN,
        "heartbeat_at": beat,
    }


class Running(BaseModel):
    running: bool


def _status(cfg) -> dict:
    beat = cfg.heartbeat_at
    config = {k: getattr(cfg, k) for k in Config.model_fields if k != "symbols"}
    config["symbols"] = [s for s in cfg.symbols.split(",") if s]
    return {
        "running": cfg.running,
        "alive": beat is not None and datetime.now(timezone.utc) - beat <= ALIVE_WITHIN,
        "heartbeat_at": beat,
        "nse": _nse_status(cfg),
        "mcx": _mcx_status(cfg),
        "ema": _ema_status(cfg, ema_rules.NSE),
        "mcx_ema": _ema_status(cfg, ema_rules.MCX),
        "config": config,
    }


def _rows(query) -> list[dict]:
    return [{c.name: getattr(r, c.name) for c in r.__table__.columns} for r in query]


@asynccontextmanager
async def lifespan(_app):
    runner.start()
    nse_job.start()
    yield


app = FastAPI(title="watcher", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_allow_origins.split(",") if o.strip()],
    allow_methods=["*"], allow_headers=["*"],
)


app.include_router(browser.router, dependencies=[Depends(require_admin)])
app.include_router(journal.router, dependencies=[Depends(require_journal_reader)])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/status", dependencies=[Depends(require_admin)])
def status():
    with db.SessionLocal() as session:
        return _status(session.get(db.WatcherSettings, 1))


@app.put("/running", dependencies=[Depends(require_admin)])
def set_running(body: Running):
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        cfg.running = body.running
        session.commit()
        return _status(cfg)


@app.put("/nse", dependencies=[Depends(require_admin)])
def set_nse(body: NseSwitches):
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        if body.orders_enabled and not cfg.nse_orders_enabled and not _nse_status(cfg)["orders_configured"]:
            raise HTTPException(422, "paper orders need WATCH_ORDER_SECRET and WATCH_USER_ID on the server")
        cfg.nse_enabled, cfg.nse_orders_enabled = body.enabled, body.orders_enabled
        cfg.nse_interval_minutes = body.interval_minutes
        session.commit()
        return _status(cfg)


@app.put("/mcx", dependencies=[Depends(require_admin)])
def set_mcx(body: McxSwitches):
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        cfg.mcx_enabled = body.enabled
        session.commit()
        return _status(cfg)


@app.put("/ema", dependencies=[Depends(require_admin)])
def set_ema(body: EmaSwitches):
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        if body.orders_enabled and not cfg.ema_orders_enabled and not _nse_status(cfg)["orders_configured"]:
            raise HTTPException(422, "paper orders need WATCH_ORDER_SECRET and WATCH_USER_ID on the server")
        cfg.ema_enabled, cfg.ema_orders_enabled = body.enabled, body.orders_enabled
        session.commit()
        return _status(cfg)


@app.put("/mcx-ema", dependencies=[Depends(require_admin)])
def set_mcx_ema(body: EmaSwitches):
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        if body.orders_enabled and not cfg.mcx_ema_orders_enabled and not _nse_status(cfg)["orders_configured"]:
            raise HTTPException(422, "paper orders need WATCH_ORDER_SECRET and WATCH_USER_ID on the server")
        cfg.mcx_ema_enabled, cfg.mcx_ema_orders_enabled = body.enabled, body.orders_enabled
        session.commit()
        return _status(cfg)


@app.put("/config", dependencies=[Depends(require_admin)])
def set_config(body: Config):
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        for key, value in body.model_dump().items():
            setattr(cfg, key, ",".join(value) if key == "symbols" else value)
        session.commit()
        return _status(cfg)


@app.get("/setups", dependencies=[Depends(require_admin)])
def setups(limit: int = 50):
    with db.SessionLocal() as session:
        return _rows(session.query(db.SetupRow).order_by(db.SetupRow.bar_at.desc()).limit(max(1, min(limit, 200))))


@app.get("/observations", dependencies=[Depends(require_admin)])
def observations(limit: int = 100):
    with db.SessionLocal() as session:
        q = session.query(db.ObservationRow).order_by(db.ObservationRow.bar_at.desc(), db.ObservationRow.symbol)
        return _rows(q.limit(max(1, min(limit, 500))))
