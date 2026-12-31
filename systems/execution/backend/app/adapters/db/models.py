"""SQLAlchemy ORM models mirroring infra/postgres/init/02-execution.sql.

Table DDL lives in that init script, not here. If you add a column,
update both places.
"""

import uuid

from sqlalchemy import BigInteger, Boolean, Column, Date, ForeignKey, Integer, LargeBinary, Numeric, SmallInteger, Text, Time, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import declarative_base, deferred

from app.config import settings

Base = declarative_base()
SCHEMA = settings.database_schema


class Settings(Base):
    """NULL user_id = the legacy platform-wide row (automated Strategy-
    driven flow); non-NULL = one SaaS user's own settings - see
    infra/postgres/init/02-execution.sql's own comment on this table."""

    __tablename__ = "settings"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=True)
    timezone = Column(Text, nullable=False)
    # CRYPTO only, nullable - see ExecutionSettings.usdinr_rate in app/domain/models.py.
    usdinr_rate = Column(Numeric, nullable=True)
    review_reminders = Column(Boolean, nullable=False, default=True)  # migration 078
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class Account(Base):
    """NULL user_id = the legacy platform-wide account for this segment
    (automated Strategy-driven flow); non-NULL = one SaaS user's own
    account - see infra/postgres/init/02-execution.sql's own comment."""

    __tablename__ = "accounts"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=True)
    segment = Column(Text, nullable=False)  # 'NSE' | 'MCX' | 'CRYPTO'
    # 'intraday' = the everyday paper balance, 'positional' = the hard-separate balance for multi-day spot trades (migration 053).
    book = Column(Text, nullable=False, default="intraday")
    starting_balance = Column(Numeric, nullable=False)
    current_balance = Column(Numeric, nullable=False)  # debited/credited by realized P&L on close
    capital_per_trade = Column(Numeric, nullable=False)
    risk_per_trade_pct = Column(Numeric, nullable=False)
    # Manual tab only (ManualTab.tsx's computeRR) - minimum reward:risk a
    # manual order's Limit(or LTP)/Target/SL Limit must clear before the
    # Add/Update button will place/update it. Not read by the automated
    # Strategy-resolved order path at all.
    min_reward_risk_ratio = Column(Numeric, nullable=False, default=4)
    # Manual tab only (ManualTab.tsx) - spot/future rows only (options
    # have no comparable premium-vs-spot risk figure, same reasoning
    # min_reward_risk_ratio's own RR calc already excludes them for). When
    # true and a flat stop-loss + entry price are both known, the Lot
    # field auto-computes from risk_per_trade_pct/capital_per_trade (same
    # formula position_manager.compute_risk_based_quantity uses
    # server-side) and locks to that value - the computed count is then
    # sent as an explicit quantity at order time, same as a manually
    # typed one, so this needs no new server-side enforcement of its own.
    enforce_risk_based_lots = Column(Boolean, nullable=False, default=False)
    # CRYPTO and NSE (both MTF positional spot AND intraday MIS margin,
    # same field for both - see position_manager.open_position/
    # open_manual_position's own sizing branches), harmlessly unused for
    # MCX - see app/domain/models.py's AccountOut.leverage.
    leverage = Column(Numeric, nullable=False, default=1)
    # NSE only (both MTF and intraday MIS margin, same scope as leverage
    # above but NOT applied to CRYPTO's own leverage - see
    # position_manager.open_position/open_manual_position). Shaves this %
    # off the leveraged effective_capital before sizing, as headroom
    # against slippage between the signal/order price and the actual fill
    # price - without it, a position sized against the full leveraged
    # notional could exceed the account's real margin capacity on a fill
    # that's even slightly worse than the price it was sized against.
    # Default 10 (not 0) - see app/domain/models.py's AccountOut.leverage_buffer_pct.
    leverage_buffer_pct = Column(Numeric, nullable=False, default=10)
    # NSE MTF only - see infra/postgres/init/02-execution.sql's own comment.
    mtf_annual_interest_rate_pct = Column(Numeric, nullable=True)
    # NULL means never force-closed (CRYPTO's default) - see app/domain/models.py's AccountOut.square_off_time.
    square_off_time = Column(Time, nullable=True)
    # Live-broker-adapter P0 (see docs/architecture.md) - one of TWO gates
    # (alongside LIVE_TRADING_KILL_SWITCH, app/config.py) that must both
    # pass before any real order reaches Dhan for this account.
    live_trading_enabled = Column(Boolean, nullable=False, default=False)
    # When/what the person acknowledged when last turning live trading ON
    # (see app/domain/live_gate.py's CONSENT_VERSION). Kept after it is
    # turned off, as an audit trail; a fresh consent is demanded on every
    # re-enable.
    live_trading_consent_at = Column(TIMESTAMP(timezone=True), nullable=True)
    live_trading_consent_version = Column(Text, nullable=True)
    # Refuse a spot/future manual order that has no stop-loss (see
    # position_manager.open_manual_position). Existing accounts were added
    # with this OFF (migration 016); accounts created from now on default to
    # ON. Option groups take their stop after entry, so they are not covered.
    require_stop_loss = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    # Nets Indian brokerage/STT/exchange/SEBI/stamp/GST into P&L on close (NSE/MCX) - see
    # app/domain/india_charges.py and migrations/021-india-charges.sql. Off for pre-existing accounts.
    apply_charges = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    # Basis points of slippage netted into P&L on close for market-type fills - see app/domain/slippage.py
    # and migrations/022-slippage.sql. 0 = off (pre-existing accounts); new accounts default to 5.
    slippage_bps = Column(Numeric, nullable=False, default=5, server_default=text("5"))
    max_order_value = Column(Numeric, nullable=True)
    max_daily_loss = Column(Numeric, nullable=True)
    # A user's own declared execution timeframe for this segment
    # (default_interval, e.g. "5min") + its auto-suggested-but-editable
    # higher-timeframe pairing (default_higher_interval) - a personal
    # preference only, read by nothing sizing/order-related. Exists purely
    # so the Discipline score's "Timeframe consistency" component has
    # something to compare a manual trade's own entry_interval (see
    # Position/OptionPositionGroup above) against. NULL until the user
    # opts in via "Your account" - see app/domain/models.py's AccountOut.
    default_interval = Column(Text)
    default_higher_interval = Column(Text)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class StrategyAccount(Base):
    """Optional per-strategy override of Account's capital pool - see
    infra/postgres/init/02-execution.sql's own comment on this table for
    the full reasoning. No leverage/square_off_time columns (those stay
    segment-only, always read from Account regardless)."""

    __tablename__ = "strategy_accounts"
    __table_args__ = {"schema": SCHEMA}

    strategy_id = Column(UUID(as_uuid=True), primary_key=True)  # no FK - see table comment
    segment = Column(Text, nullable=False)
    starting_balance = Column(Numeric, nullable=False)
    current_balance = Column(Numeric, nullable=False)
    capital_per_trade = Column(Numeric, nullable=False)
    risk_per_trade_pct = Column(Numeric, nullable=False)
    # Live-broker-adapter P3 item 14 - see infra/postgres/init/
    # 02-execution.sql's own comment on this column.
    live_trading_user_id = Column(UUID(as_uuid=True), nullable=True)
    live_trading_enabled = Column(Boolean, nullable=False, default=False)
    # When/what the person acknowledged when last turning live trading ON
    # (see app/domain/live_gate.py's CONSENT_VERSION). Kept after it is
    # turned off, as an audit trail; a fresh consent is demanded on every
    # re-enable.
    live_trading_consent_at = Column(TIMESTAMP(timezone=True), nullable=True)
    live_trading_consent_version = Column(Text, nullable=True)
    max_order_value = Column(Numeric, nullable=True)
    max_daily_loss = Column(Numeric, nullable=True)
    # The strategy's creator (from signal-engine, at create time). NULL =
    # platform/legacy: admins and the named live user only. See
    # infra/postgres/migrations/018-strategy-account-owner.sql.
    owner_user_id = Column(UUID(as_uuid=True), nullable=True)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class ChecklistItem(Base):
    """One row per pre-trade discipline checklist item (Manual tab only) -
    see infra/postgres/init/02-execution.sql's own comment on this table
    for the full design, including why it's edited in place rather than
    referenced by id from Position/OptionPositionGroup.plan_checklist."""

    __tablename__ = "checklist_items"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL = the platform default template; non-NULL = one user's own
    # editable copy - see infra/postgres/init/02-execution.sql's own
    # comment on this table.
    user_id = Column(UUID(as_uuid=True), nullable=True)
    label = Column(Text, nullable=False)
    # 'plan' (pre-trade, gates ManualTab.tsx's own Add button), 'review'
    # (post-trade, self-assessed in the review banner - not required to
    # all be checked), or 'day' (once per calendar day per segment, via
    # GET/PUT /daily-checklist - see execution.daily_checklist_log). See
    # infra/postgres/init/02-execution.sql's own comment on this table.
    phase = Column(Text, nullable=False, default="plan")
    # Empty list (default) = applies to every segment - see that column's
    # own comment on execution.checklist_items.
    segments = Column(ARRAY(Text), nullable=False, default=list)
    sort_order = Column(Integer, nullable=False, default=0)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class DailyChecklistLog(Base):
    """One row per (calendar day, segment) submission of the 'day'-phase
    checklist - see infra/postgres/init/02-execution.sql's own comment on
    this table for the full design."""

    __tablename__ = "daily_checklist_log"
    __table_args__ = {"schema": SCHEMA}

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    log_date = Column(Date, primary_key=True)
    segment = Column(Text, primary_key=True)
    answers = Column(JSONB(none_as_null=True), nullable=False)
    # One free-text observation for the whole (day, segment) submission,
    # not per item - see infra/postgres/init/02-execution.sql's own
    # comment on this table.
    notes = Column(Text)
    submitted_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class TradingSession(Base):
    """One row per check-in/check-out INSTANCE (not per day - a
    (log_date, segment) can have several, e.g. checked in, broke for
    lunch, checked in again) - see infra/postgres/init/02-execution.sql's
    own comment on this table for the full design. Deliberately separate
    from DailyChecklistLog above (a different concept) rather than two
    more columns there - that table's `answers` is NOT NULL (a checklist
    snapshot only exists once actually submitted), but a session can
    start with no checklist submission at all.
    `checked_out_at` NULL means this is the currently OPEN session for
    its (log_date, segment) - check_in_trading_session refuses to open a
    second one while one's already open, and check_out_trading_session
    always targets this one row."""

    __tablename__ = "trading_sessions"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    log_date = Column(Date, nullable=False)
    segment = Column(Text, nullable=False)
    checked_in_at = Column(TIMESTAMP(timezone=True), nullable=False)
    checked_out_at = Column(TIMESTAMP(timezone=True))


class TradeImage(Base):
    """A screenshot/chart snapshot attached to a closed manual trade for
    future review - see infra/postgres/init/02-execution.sql's own
    comment on this table for the full design, including why exactly one
    of position_id/option_group_id is set and why bytea over a filesystem
    path."""

    __tablename__ = "trade_images"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    position_id = Column(UUID(as_uuid=True), nullable=True)
    option_group_id = Column(UUID(as_uuid=True), nullable=True)
    content_type = Column(Text, nullable=False)
    image_data = Column(LargeBinary, nullable=False)
    uploaded_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    # What the picture is and what the trade looked like when it was taken (migration 056).
    kind = Column(Text, nullable=False, default="upload")
    caption = Column(Text)
    entry_price = Column(Numeric)
    stop_price = Column(Numeric)
    target_price = Column(Numeric)


class OptionPositionGroup(Base):
    """One row per multi-leg option order (Phase 4d of the options
    trading module - see docs/architecture.md) - owns the COMBINED SL/
    target/status/P&L a spread's legs share. Each leg itself is a
    Position row below, linked back here via Position.option_group_id."""

    __tablename__ = "option_position_groups"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL = the automated Strategy-driven flow; non-NULL = a SaaS user's
    # own manual option order - see infra/postgres/init/02-execution.sql's
    # own comment on positions.user_id (identical convention).
    user_id = Column(UUID(as_uuid=True), nullable=True)
    signal_id = Column(UUID(as_uuid=True), nullable=False, unique=True)
    # NULL = manually opened (Manual tab, no auto-provisioned Strategy as
    # of 2026-08-14) - same nullability/meaning as Position.strategy_id.
    strategy_id = Column(UUID(as_uuid=True), nullable=True)
    underlying_symbol = Column(Text, nullable=False)
    exchange = Column(Text, nullable=False)
    segment = Column(Text, nullable=False)
    strategy_type = Column(Text, nullable=False)
    action = Column(Text, nullable=False)
    horizon = Column(Text, nullable=False)
    quantity = Column(Numeric)
    net_debit = Column(Numeric)
    # The two legs' own strike difference, frozen at open - NULL for a naked (single-leg) group.
    # See infra/postgres/init/02-execution.sql's own comment on this column.
    strike_width = Column(Numeric)
    # Discipline v2: what the system's own sizing would have bought at open (NULL = not worked out). See migration 034.
    system_quantity = Column(Numeric)
    # Discipline v2: how the person felt after a loss or an early exit (calm/fearful/greedy/fomo). See migration 035.
    emotion_tag = Column(Text)
    # Post-trade review by cause (migration 065, app/domain/trade_review.py): the earliest failed level, the confirmed mistake tags, and the
    # regime/trend the ticket showed at order time.
    root_cause = Column(Text)
    mistake_tags = Column(JSONB)
    entry_context = Column(JSONB)
    combined_stop_loss_price = Column(Numeric)
    combined_target_price = Column(Numeric)
    sl_scope = Column(Text, nullable=False, default="combined")
    # Underlying's own LTP at open (best-effort, may be NULL) and an
    # optional stop expressed on THAT price instead of the combined
    # premium - independent of sl_scope, checked separately in
    # _evaluate_option_group_exits. See infra/postgres/init/02-execution.sql.
    entry_spot_price = Column(Numeric)
    spot_stop_loss_price = Column(Numeric)
    # Trailing/auto-compute bookkeeping for spot_stop_loss_price - see
    # infra/postgres/init/02-execution.sql's own comment on this column
    # group for why it's separate from combined_stop_loss_price/sl_scope
    # above.
    spot_stop_loss_trailing_enabled = Column(Boolean, nullable=False, default=False)
    spot_stop_loss_indicator_type = Column(Text)
    spot_stop_loss_indicator_params = Column(JSONB(none_as_null=True))
    spot_stop_loss_interval = Column(Text)
    stop_loss_future_symbol = Column(Text)
    stop_loss_future_exchange = Column(Text)
    # Delta Exchange trading-fee simulation (app/domain/delta_fees.py) -
    # CRYPTO only, combined across both legs. See infra/postgres/init/
    # 02-execution.sql's own comment on this column group.
    open_fee = Column(Numeric)
    close_fee = Column(Numeric)
    # Indian charges netted into pnl at close (NSE/MCX, when the account has apply_charges): the
    # total and the breakdown + schedule version. NULL = none applied. See app/domain/india_charges.py.
    charges = Column(Numeric)
    charges_detail = Column(JSONB(none_as_null=True))
    # Slippage netted into pnl at close (own currency); NULL = none applied. See app/domain/slippage.py.
    slippage_cost = Column(Numeric)
    # The USD/INR rate a CRYPTO trade's P&L was credited at (migrations/051); NULL for NSE/MCX and for trades closed before it existed.
    usdinr_at_close = Column(Numeric)
    status = Column(Text, nullable=False, default="OPEN")
    rejection_reason = Column(Text)
    exit_reason = Column(Text)
    exit_time = Column(TIMESTAMP(timezone=True))
    pnl = Column(Numeric)
    square_off_time = Column(Time)
    # Trade discipline checklist (Manual tab only) - see infra/postgres/
    # init/02-execution.sql's own comment on these 4 columns.
    plan_checklist = Column(JSONB(none_as_null=True))
    reviewed_at = Column(TIMESTAMP(timezone=True))
    review_violation = Column(Boolean)
    review_notes = Column(Text)
    review_checklist = Column(JSONB(none_as_null=True))
    # 'market' | 'limit' - see infra/postgres/init/02-execution.sql's own
    # comment on this column. NULL for every Strategy-driven group.
    order_type = Column(Text)
    # Live Chart trade panel discipline flags + server-enforced spot
    # take-profit - see infra/postgres/init/02-execution.sql's own comment.
    # spot_target_price is the option-group sibling of spot_stop_loss_price,
    # checked against the underlying's own price in _evaluate_option_group_exits.
    trend_followed = Column(Boolean)
    risk_managed = Column(Boolean)
    spot_target_price = Column(Numeric)
    # Free-text journal note (PUT /option-groups/{id}/notes) - editable any
    # time, OPEN or CLOSED. Not review_notes (the gated review writeup).
    notes = Column(Text)
    # Structured trade journal - see the Position mirror above.
    setup_tag = Column(Text)
    confidence = Column(SmallInteger)
    # Immutable snapshot of setup_tag/confidence at order time + whether
    # this fill came from the auto-trader - see the Position mirror below
    # and infra/postgres/init/02-execution.sql.
    entry_setup_tag = Column(Text)
    entry_confidence = Column(SmallInteger)
    auto_traded = Column(Boolean, nullable=False, default=False)
    # 'agent' / 'agent-ema' = opened by the watch jobs (api/routes/agent_orders.py); NULL = everything else. client_ref makes a repeat
    # request return the first order (migration 073).
    source = Column(Text)
    client_ref = Column(Text)
    # The chart interval this trade was actually placed on (e.g. "5min") -
    # a pure journal label, same "just a caller-resolved value" pattern
    # order_type already uses. NULL for Strategy-driven rows and every
    # pre-migration trade. Feeds the Discipline score's "Timeframe
    # consistency" component - see app/domain/models.py's AccountOut.
    entry_interval = Column(Text)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL = the automated Strategy-driven flow; non-NULL = a SaaS user's
    # own manually-placed trade (always paired with strategy_id IS NULL) -
    # see infra/postgres/init/02-execution.sql's own comment.
    user_id = Column(UUID(as_uuid=True), nullable=True)
    signal_id = Column(UUID(as_uuid=True), nullable=False)
    # Nullable: NULL means manually opened (Manual tab), bypassing
    # signal-generation/signal-processing entirely.
    strategy_id = Column(UUID(as_uuid=True), nullable=True)
    symbol = Column(Text, nullable=False)
    exchange = Column(Text, nullable=False)
    # Which execution.accounts row this position was sized against and
    # (once closed) credited/debited on - copied from the resolved order
    # at open time.
    segment = Column(Text, nullable=False)
    action = Column(Text, nullable=False)
    horizon = Column(Text, nullable=False)
    instrument_type = Column(Text, nullable=False)
    quantity = Column(Numeric)  # nullable - REJECTED positions were never sized
    entry_price = Column(Numeric, nullable=False)
    entry_time = Column(TIMESTAMP(timezone=True), server_default=func.now())
    exit_price = Column(Numeric)
    exit_time = Column(TIMESTAMP(timezone=True))
    pnl = Column(Numeric)
    status = Column(Text, nullable=False, default="OPEN")
    rejection_reason = Column(Text)
    # Live-broker-adapter P1 - see infra/postgres/init/02-execution.sql's
    # own comment on this column.
    is_live_broker_order = Column(Boolean, nullable=False, default=False)
    # Live-broker-adapter P3 item 14 - see infra/postgres/init/
    # 02-execution.sql's own comment on this column.
    live_trading_user_id = Column(UUID(as_uuid=True), nullable=True)
    stop_loss_price = Column(Numeric)  # current (may trail) - null if the strategy set no stop-loss method
    initial_stop_loss_price = Column(Numeric)  # audit trail - the stop as computed at open, never changes
    # Discipline v2: what the system's risk sizing would have bought at open, same unit as quantity (NULL = not worked out).
    system_quantity = Column(Numeric)
    # Discipline v2: how the person felt after a loss or an early exit (calm/fearful/greedy/fomo). See migration 035.
    emotion_tag = Column(Text)
    # Post-trade review by cause (migration 065, app/domain/trade_review.py): the earliest failed level, the confirmed mistake tags, and the
    # regime/trend the ticket showed at order time.
    root_cause = Column(Text)
    mistake_tags = Column(JSONB)
    entry_context = Column(JSONB)
    target_price = Column(Numeric)
    trailing_stop_enabled = Column(Boolean, nullable=False, default=False)
    # Copied from the Strategy at open time - the exit-monitor job's
    # trailing logic uses these to recompute a candidate stop without
    # calling signal-generation again.
    stop_loss_method = Column(Text)
    stop_loss_interval = Column(Text)
    stop_loss_percent = Column(Numeric)
    stop_loss_indicator_type = Column(Text)
    # none_as_null=True - a bare None otherwise serializes as the JSON 'null'
    # literal, not SQL NULL (see signal-generation's identical Strategy
    # column - a real bug there, fixed 2026-08-14, since its own
    # stop_loss_fields_consistent CHECK does "IS NULL" comparisons; no such
    # constraint here, but kept consistent).
    stop_loss_indicator_params = Column(JSONB(none_as_null=True))
    # stop_loss_method='breakeven' only - has the stop already snapped to
    # entry_price and frozen there? Never explicitly set at open time (a
    # brand-new position is always False) - default=False client-side is
    # enough, see position_manager.py's _evaluate_exits.
    breakeven_triggered = Column(Boolean, nullable=False, default=False)
    # Copied from ResolvedOrder.exit_condition at open time (or NULL) -
    # independent of the stop-loss/target columns above, see
    # app.domain.exit_condition and _evaluate_exits' own exit_condition
    # branch. none_as_null=True, same reasoning as stop_loss_indicator_params.
    exit_condition = Column(JSONB(none_as_null=True))
    # 'square_off' | 'stop_loss' | 'target' | 'exit_condition' | 'manual' | 'counter_signal' | 'liquidation', set when status becomes CLOSED
    exit_reason = Column(Text)
    # The square-off time this position's Strategy set (required there) -
    # copied at open time, never changed afterward. NULL only for
    # REJECTED rows that never got this far. See position_manager.open_position.
    square_off_time = Column(Time)
    # Delta Exchange fee/liquidation simulation (app/domain/delta_fees.py) -
    # CRYPTO + instrument_type='future' only, NULL otherwise. See
    # infra/postgres/init/02-execution.sql's own comment on this column group.
    open_fee = Column(Numeric)
    close_fee = Column(Numeric)
    # Indian charges netted into pnl at close (NSE/MCX, when the account has apply_charges): the
    # total and the breakdown + schedule version. NULL = none applied. See app/domain/india_charges.py.
    charges = Column(Numeric)
    charges_detail = Column(JSONB(none_as_null=True))
    # Slippage netted into pnl at close (own currency); NULL = none applied. See app/domain/slippage.py.
    slippage_cost = Column(Numeric)
    # The USD/INR rate a CRYPTO trade's P&L was credited at (migrations/051); NULL for NSE/MCX and for trades closed before it existed.
    usdinr_at_close = Column(Numeric)
    # Also reused (not CRYPTO-only) for an NSE MTF positional spot position's
    # own capital posted - see infra/postgres/init/02-execution.sql.
    margin_posted = Column(Numeric)
    liquidation_price = Column(Numeric)
    # NSE MTF only - see infra/postgres/init/02-execution.sql's own comment.
    mtf_interest_rate_pct = Column(Numeric)
    interest_charged = Column(Numeric)
    # Trade discipline checklist (Manual tab only) - see infra/postgres/
    # init/02-execution.sql's own comment on these 4 columns. NULL for
    # every Strategy-driven (non-manual) position and for every leg of a
    # manual OPTION order - the checklist/review gate lives on the option
    # GROUP row instead (OptionPositionGroup.plan_checklist etc. above),
    # not on each individual leg Position.
    plan_checklist = Column(JSONB(none_as_null=True))
    reviewed_at = Column(TIMESTAMP(timezone=True))
    review_violation = Column(Boolean)
    review_notes = Column(Text)
    review_checklist = Column(JSONB(none_as_null=True))
    # 'market' | 'limit' - see infra/postgres/init/02-execution.sql's own
    # comment on this column. NULL for every Strategy-driven position and
    # every individual option leg, same scoping as plan_checklist above.
    order_type = Column(Text)
    # Live Chart trade panel discipline flags - see infra/postgres/init/
    # 02-execution.sql. NULL for every Strategy-driven position and every
    # individual option leg (the flags live on the option GROUP row).
    trend_followed = Column(Boolean)
    risk_managed = Column(Boolean)
    # Free-text journal note (PUT /positions/{id}/notes) - editable any
    # time, OPEN or CLOSED. Not review_notes (the gated review writeup).
    notes = Column(Text)
    # Structured trade journal: setup_tag (from manualOrder.ts's fixed
    # list) + confidence (1-5 at entry). Set at order time, editable via
    # PUT /positions/{id}/tags. Feed Trading Performance's by-setup slice.
    setup_tag = Column(Text)
    confidence = Column(SmallInteger)
    # Immutable snapshot of setup_tag/confidence as declared at order time
    # (setup_tag/confidence stay editable for the post-trade review). The
    # Discipline score's "plan review" component wants both a before
    # (these) and an after. auto_traded: this fill came from the Intraday
    # SuperTrend auto-trader - the Discipline score skips it. See
    # infra/postgres/init/02-execution.sql.
    entry_setup_tag = Column(Text)
    entry_confidence = Column(SmallInteger)
    auto_traded = Column(Boolean, nullable=False, default=False)
    # 'agent' / 'agent-ema' = opened by the watch jobs (api/routes/agent_orders.py); NULL = everything else. client_ref makes a repeat
    # request return the first order (migration 073).
    source = Column(Text)
    client_ref = Column(Text)
    # See the OptionPositionGroup mirror above.
    entry_interval = Column(Text)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    # Which option_position_groups row this leg belongs to - NULL for
    # every ordinary spot/future position. See docs/architecture.md
    # Phase 4d.
    option_group_id = Column(UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.option_position_groups.id"))


class PositionPnlSnapshot(Base):
    """Unrealized-P&L time series for one Position, recorded every
    exit-monitor tick while it's OPEN - see infra/postgres/init/
    02-execution.sql's own comment on this table for the full design."""

    __tablename__ = "position_pnl_snapshots"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    position_id = Column(UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.positions.id", ondelete="CASCADE"), nullable=False)
    cmp = Column(Numeric, nullable=False)
    unrealized_pnl = Column(Numeric, nullable=False)
    recorded_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class AccountEquitySnapshot(Base):
    """One row per account per day (see infra/postgres/migrations/
    020-account-equity-snapshots.sql for the full design): the day's last
    recorded balance / unrealized P&L / equity. Sparse; is_reset_point starts
    a new curve."""

    __tablename__ = "account_equity_snapshots"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id = Column(UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.accounts.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(UUID(as_uuid=True), nullable=True)
    segment = Column(Text, nullable=False)
    snapshot_date = Column(Date, nullable=False)
    starting_balance = Column(Numeric, nullable=False)
    balance = Column(Numeric, nullable=False)
    unrealized_pnl = Column(Numeric, nullable=False, default=0)
    equity = Column(Numeric, nullable=False)
    open_positions = Column(Integer, nullable=False, default=0)
    is_reset_point = Column(Boolean, nullable=False, default=False)
    taken_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class PendingOrder(Base):
    """A server-side pending (limit) order: armed now, fired by a scheduler job
    when the underlying crosses trigger_price. Paper only. See
    infra/postgres/migrations/023-pending-orders.sql and
    app/domain/pending_orders.py."""

    __tablename__ = "pending_orders"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    segment = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    action = Column(Text, nullable=False)
    strategy = Column(Text, nullable=False)  # 'future' | 'naked' | 'spread' | 'credit_spread' | 'spot' (positional)
    moneyness = Column(Text)
    trigger_price = Column(Numeric, nullable=False)
    started_above = Column(Boolean, nullable=False)
    stop_loss_price = Column(Numeric)
    target_price = Column(Numeric)
    quantity = Column(Numeric)
    trend_followed = Column(Boolean, nullable=False, default=False)
    risk_managed = Column(Boolean, nullable=False, default=False)
    setup_tag = Column(Text)
    confidence = Column(SmallInteger)
    entry_interval = Column(Text)
    status = Column(Text, nullable=False, default="pending")
    status_reason = Column(Text)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    triggered_at = Column(TIMESTAMP(timezone=True))
    last_price = Column(Numeric)
    last_checked_at = Column(TIMESTAMP(timezone=True))
    position_id = Column(UUID(as_uuid=True))
    option_group_id = Column(UUID(as_uuid=True))
    # May this order open a second position on an instrument already held? Default no: see migrations/030.
    allow_stacking = Column(Boolean, nullable=False, default=False)
    # 'positional' opens a multi-day spot hold on the positional book; source_note_id is the plan note it was armed from (migration 054).
    horizon = Column(Text, nullable=False, default="intraday")
    source_note_id = Column(UUID(as_uuid=True))
    # The chart as planned when the order was placed; attached to the position when it fills (migration 056).
    plan_snapshot = deferred(Column(LargeBinary))
    # The order-time read (the system's, and the person's own when they changed it) carried to the position when it fills (migration 067).
    entry_context = Column(JSONB)
    # The legs an option order was armed for, and the person's reason (migration 055).
    primary_strike = Column(Numeric)
    second_strike = Column(Numeric)
    expiry = Column(Text)
    spread_width = Column(SmallInteger)
    notes = Column(Text)
    # A market order placed while the market is closed: no price trigger, placed on the first pass after the open (migration 057).
    fire_when_open = Column(Boolean, nullable=False, default=False)
    combined_stop_loss_price = Column(Numeric)
    combined_target_price = Column(Numeric)


class SpreadBotSettings(Base):
    """One user's switch and limits for the intraday credit-spread bot (app/domain/spread_bot.py, migration 059). Off by default."""

    __tablename__ = "spread_bot_settings"
    __table_args__ = {"schema": SCHEMA}

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    enabled = Column(Boolean, nullable=False, default=False)
    risk_pct = Column(Numeric, nullable=False, default=1)
    symbols = Column(Text, nullable=False, default="NIFTY,BANKNIFTY")
    entry_from = Column(Time, nullable=False)
    entry_to = Column(Time, nullable=False)
    min_votes = Column(SmallInteger, nullable=False, default=3)
    width_strikes = Column(SmallInteger, nullable=False, default=2)
    max_trades_per_day = Column(SmallInteger, nullable=False, default=2)
    strategy_mode = Column(Text, nullable=False, default="credit_spread")  # 'credit_spread' | 'auto' (migration 061)
    daily_loss_pct = Column(Numeric, nullable=False, default=2)  # stop for the day after losing this % of the balance (migration 062)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class SpreadBotDecision(Base):
    """Every decision the spread bot makes - entered, skipped or failed, and why - with the reads and numbers behind it."""

    __tablename__ = "spread_bot_decisions"
    __table_args__ = {"schema": SCHEMA}

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    symbol = Column(Text, nullable=False)
    decided_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    outcome = Column(Text, nullable=False)
    reason = Column(Text, nullable=False)
    votes = Column(JSONB)
    detail = Column(JSONB)
    group_id = Column(UUID(as_uuid=True))


class InboxItem(Base):
    """One line of the in-app inbox (migration 066, app/domain/inbox.py): an event or a self-clearing to-do, unread until read_at is set."""

    __tablename__ = "inbox_items"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    kind = Column(Text, nullable=False)
    category = Column(Text, nullable=False)
    severity = Column(Text, nullable=False, default="info")
    title = Column(Text, nullable=False)
    body = Column(Text)
    link = Column(Text)
    dedupe_key = Column(Text)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    read_at = Column(TIMESTAMP(timezone=True))
    dismissed_at = Column(TIMESTAMP(timezone=True))
    resolved_at = Column(TIMESTAMP(timezone=True))


class StudyNote(Base):
    """One note from the thoughts-and-plans panel under a chart - see infra/postgres/migrations/031-study-notes.sql
    and app/domain/study_notes.py. `snapshot_png` is deferred so listing notes never pulls the images."""

    __tablename__ = "study_notes"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    segment = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    interval = Column(Text)
    text = Column(Text, nullable=False)
    tag = Column(Text)
    context = Column(JSONB(none_as_null=True))
    position_id = Column(UUID(as_uuid=True))
    option_group_id = Column(UUID(as_uuid=True))
    snapshot_png = deferred(Column(LargeBinary))
    # The chart with only a header: what a published idea uses (migration 045).
    snapshot_clean_png = deferred(Column(LargeBinary))
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class OptionGroupPnlSnapshot(Base):
    """Combined-premium unrealized-P&L time series for one
    OptionPositionGroup - the group-level counterpart to
    PositionPnlSnapshot above."""

    __tablename__ = "option_group_pnl_snapshots"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    option_group_id = Column(UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.option_position_groups.id", ondelete="CASCADE"), nullable=False)
    combined_price = Column(Numeric, nullable=False)
    unrealized_pnl = Column(Numeric, nullable=False)
    recorded_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class BrokerOrder(Base):
    """One real order attempt (entry, exit, or a resting stop-loss) sent to
    Dhan - see infra/postgres/init/02-execution.sql's own comment on this
    table for the full submit-then-crash idempotency design (live-broker-
    adapter plan P0 item 3). No FK ondelete behavior needed on position_id/
    option_group_id beyond the plain REFERENCES the SQL already declares -
    this schema never models deletes (same convention trade_images above
    already follows)."""

    __tablename__ = "broker_orders"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=True)
    position_id = Column(UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.positions.id"), nullable=True)
    option_group_id = Column(UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.option_position_groups.id"), nullable=True)
    purpose = Column(Text, nullable=False)  # 'entry' | 'exit' | 'stop_loss'
    client_order_id = Column(Text, nullable=False, unique=True)
    broker_order_id = Column(Text, nullable=True)
    status = Column(Text, nullable=False, default="submitting")  # 'submitting'|'pending'|'traded'|'rejected'|'cancelled'|'failed'
    exchange = Column(Text, nullable=False)  # 'NSE' | 'MCX'
    symbol = Column(Text, nullable=False)
    segment = Column(Text, nullable=False)  # 'NSE' | 'MCX'
    action = Column(Text, nullable=False)  # 'BUY' | 'SELL'
    quantity = Column(Integer, nullable=False)  # in the app's units, as are filled_quantity and positions.quantity
    # Units per unit Dhan counts in: the lot size on MCX (Dhan's quantity is lots there), 1 on NSE.
    quantity_multiplier = Column(Integer, nullable=False, default=1)
    order_type = Column(Text, nullable=False)  # 'MARKET'|'LIMIT'|'STOP_LOSS'|'STOP_LOSS_MARKET'
    product_type = Column(Text, nullable=False)  # 'CNC'|'INTRADAY'|'MARGIN'|'MTF'
    price = Column(Numeric, nullable=True)
    trigger_price = Column(Numeric, nullable=True)
    filled_quantity = Column(Integer, nullable=False, default=0)
    average_fill_price = Column(Numeric, nullable=True)
    raw_response = Column(JSONB(none_as_null=True))
    failure_reason = Column(Text, nullable=True)
    requested_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now())


class PositionEvent(Base):
    """One attempt to move a stop-loss or target on an open position or option group - accepted or refused. See
    infra/postgres/migrations/032-position-events.sql and app/domain/stop_rules.py."""

    __tablename__ = "position_events"
    __table_args__ = {"schema": SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True))
    position_id = Column(UUID(as_uuid=True))
    option_group_id = Column(UUID(as_uuid=True))
    field = Column(Text, nullable=False)
    move = Column(Text, nullable=False)
    old_price = Column(Numeric)
    new_price = Column(Numeric)
    source = Column(Text, nullable=False)
    accepted = Column(Boolean, nullable=False, default=True)
    refused_reason = Column(Text)
    price_at_event = Column(Numeric)
    atr = Column(Numeric)
    atr_interval = Column(Text)
    tight_trail = Column(Boolean)
    note = Column(Text)  # the person's own reason for the move (migration 052)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
