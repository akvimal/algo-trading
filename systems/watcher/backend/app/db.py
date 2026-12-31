"""ORM mirror of infra/postgres/init/06-watcher.sql (migrations 070-072, 074)."""

from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, Boolean, Column, Date, DateTime, Float, Integer, SmallInteger, Text, Time, create_engine, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()
ARGS = {"schema": "watcher"}
Data = JSON().with_variant(JSONB, "postgresql")


class WatcherSettings(Base):
    __tablename__ = "settings"
    __table_args__ = ARGS
    id = Column(SmallInteger, primary_key=True)
    running = Column(Boolean, nullable=False, default=True)
    symbols = Column(Text, nullable=False, default="BTCUSD,ETHUSD")
    entry_interval = Column(Text, nullable=False, default="3min")
    structure_interval = Column(Text, nullable=False, default="15min")
    swing_lookback = Column(Integer, nullable=False, default=5)
    ob_lookback = Column(Integer, nullable=False, default=20)
    min_risk_reward = Column(Float, nullable=False, default=1.5)
    oi_rule = Column(Text, nullable=False, default="agree")
    oi_window = Column(Text, nullable=False, default="15m")
    window_from = Column(Time)
    window_to = Column(Time)
    heartbeat_at = Column(DateTime(timezone=True))
    nse_heartbeat_at = Column(DateTime(timezone=True))
    nse_summary_day = Column(Date)  # the last day whose end-of-session Telegram summary went out
    mcx_summary_day = Column(Date)
    nse_enabled = Column(Boolean, nullable=False, default=True)  # judge new candles; open trades are managed either way
    nse_orders_enabled = Column(Boolean, nullable=False, default=False)  # place paper orders
    nse_interval_minutes = Column(SmallInteger, nullable=False, default=1)  # trigger candle: 1, 3 or 5
    mcx_enabled = Column(Boolean, nullable=False, default=False)  # judge MCX candles; MCX is journal only
    ema_enabled = Column(Boolean, nullable=False, default=False)  # judge NIFTY EMA crosses (app/ema_job.py)
    ema_orders_enabled = Column(Boolean, nullable=False, default=False)  # place them on paper
    mcx_ema_enabled = Column(Boolean, nullable=False, default=False)  # the same for GOLDM and CRUDEOILM (077)
    mcx_ema_orders_enabled = Column(Boolean, nullable=False, default=False)


class OrderBlockRow(Base):
    __tablename__ = "order_blocks"
    __table_args__ = ARGS
    symbol = Column(Text, primary_key=True)
    interval = Column(Text, primary_key=True)
    kind = Column(Text, primary_key=True)
    origin_at = Column(DateTime(timezone=True), primary_key=True)
    proximal = Column(Float, nullable=False)
    distal = Column(Float, nullable=False)
    first_seen = Column(DateTime(timezone=True), server_default=func.now())
    last_seen = Column(DateTime(timezone=True), server_default=func.now())


class SetupRow(Base):
    __tablename__ = "setups"
    __table_args__ = ARGS
    setup_id = Column(Text, primary_key=True)
    symbol = Column(Text, nullable=False)
    direction = Column(Text, nullable=False)
    bar_at = Column(DateTime(timezone=True), nullable=False)
    entry = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    target = Column(Float, nullable=False)
    risk_reward = Column(Float, nullable=False)
    oi_score = Column(Float)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ObservationRow(Base):
    __tablename__ = "observations"
    __table_args__ = ARGS
    symbol = Column(Text, primary_key=True)
    interval = Column(Text, primary_key=True)
    bar_at = Column(DateTime(timezone=True), primary_key=True)
    outcome = Column(Text, nullable=False)
    reason = Column(Text, nullable=False)
    trend = Column(Text)
    oi_score = Column(Float)
    close = Column(Float)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# The browser watcher's tables (071-watcher-browser.sql).
class BrowserObservation(Base):
    __tablename__ = "browser_observations"
    __table_args__ = ARGS
    symbol = Column(Text, primary_key=True)
    bar_at = Column(DateTime(timezone=True), primary_key=True)
    outcome = Column(Text, nullable=False)
    reason = Column(Text, nullable=False)
    data = Column(Data, nullable=False)


class BrowserSetup(Base):
    __tablename__ = "browser_setups"
    __table_args__ = ARGS
    setup_id = Column(Text, primary_key=True)
    symbol = Column(Text, nullable=False)
    bar_at = Column(DateTime(timezone=True), nullable=False)
    data = Column(Data, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class BrowserBlock(Base):
    __tablename__ = "browser_blocks"
    __table_args__ = ARGS
    symbol = Column(Text, primary_key=True)
    origin_at = Column(DateTime(timezone=True), primary_key=True)
    side = Column(Text, primary_key=True)
    data = Column(Data, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now())


def aware(value: datetime) -> datetime:
    """SQLite (tests) drops the time zone; everything here is stored in UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# The NSE watch journal (072-watch-journal.sql).
Id = BigInteger().with_variant(Integer, "sqlite")


class JournalRow:
    id = Column(Id, primary_key=True, autoincrement=True)
    user_id = Column(Text, nullable=False, default="")
    exchange = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    rules_version = Column(Text, nullable=False)
    day = Column(Date, nullable=False)  # India date of the candle
    bar_at = Column(DateTime(timezone=True), nullable=False)
    verdict = Column(Text, nullable=False)
    reason = Column(Text, nullable=False)
    zone_tf = Column(Text)
    test_number = Column(Integer)
    entry = Column(Float)
    stop = Column(Float)
    target = Column(Float)
    snapshot = Column(Data, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class JournalCheck(JournalRow, Base):
    __tablename__ = "journal_checks"
    __table_args__ = ARGS


class JournalSetup(JournalRow, Base):
    __tablename__ = "journal_setups"
    __table_args__ = ARGS
    client_ref = Column(Text, nullable=False, unique=True)
    zone_kind = Column(Text, nullable=False)
    zone_origin_at = Column(Text, nullable=False)
    direction = Column(Text, nullable=False)
    initial_stop = Column(Float, nullable=False)
    status = Column(Text, nullable=False)  # skipped | not_placed | placing | open | closed | rejected | failed
    status_reason = Column(Text)
    order_id = Column(Text)
    moves = Column(Data, nullable=False, default=list)  # [{at, field: stop|target, from, to}]
    time_stop_alerted = Column(Boolean, nullable=False, default=False)
    exit_reason = Column(Text)
    pnl = Column(Float)


# EMA crossover trades, one row per cross (076-watch-ema.sql).
class EmaTrade(Base):
    __tablename__ = "ema_trades"
    __table_args__ = ARGS
    id = Column(Id, primary_key=True, autoincrement=True)
    user_id = Column(Text, nullable=False, default="")
    symbol = Column(Text, nullable=False)
    rules_version = Column(Text, nullable=False)
    day = Column(Date, nullable=False)  # India date of the candle
    bar_at = Column(DateTime(timezone=True), nullable=False)  # start of the candle that crossed
    direction = Column(Text, nullable=False)
    entry = Column(Float, nullable=False)  # underlying price
    initial_stop = Column(Float, nullable=False)
    stop = Column(Float, nullable=False)
    status = Column(Text, nullable=False)  # skipped | not_placed | placing | open | closed | rejected | failed
    status_reason = Column(Text)
    client_ref = Column(Text, nullable=False, unique=True)
    order_id = Column(Text)
    moves = Column(Data, nullable=False, default=list)
    entry_premium = Column(Float)
    exit_premium = Column(Float)
    exit_reason = Column(Text)
    pnl = Column(Float)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
