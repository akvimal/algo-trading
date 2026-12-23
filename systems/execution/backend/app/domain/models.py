"""Pydantic mirror of docs/contracts/resolved-order.schema.json (consumer
side) plus execution's own domain types. If the contract changes, change
this too."""

from datetime import date, datetime, time
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


# stop_loss_indicator_type params shapes - mirrors signal-generation's own
# EmaStopParams/SupertrendStopParams (app/domain/rule.py) exactly, but
# duplicated rather than imported (systems/* self-contained, see
# docs/architecture.md). A ResolvedOrder's own stop_loss_indicator_params
# never needs shape-checking here - signal-generation already validated it
# before publishing. ManualPositionCreate below is a new entry point with
# no such upstream validator, so execution needs its own copy of this
# dispatch to reject a malformed dict with a 422 instead of a 500 deep
# inside position_manager's _STOP_LOSS_COMPUTE_FUNCS.
class EmaStopParams(BaseModel):
    period: int = Field(gt=1)


class SupertrendStopParams(BaseModel):
    period: int = Field(gt=1)
    multiplier: float = Field(gt=0)


_STOP_LOSS_INDICATOR_PARAMS_MODELS: dict[str, type[BaseModel]] = {
    "ema": EmaStopParams,
    "supertrend": SupertrendStopParams,
}


def validate_stop_loss_indicator_params(indicator_type: str, raw: dict) -> BaseModel:
    """Raises pydantic.ValidationError (a 422 at the route layer, via
    ManualPositionCreate's own model_validator) if `raw` doesn't match
    `indicator_type`'s expected shape. Unrecognized indicator_type raises
    ValueError instead - the DB CHECK constraint on stop_loss_indicator_type
    (infra/postgres/init/02-execution.sql) is the first line of defense,
    but must be widened in lockstep with this dict and signal-generation's
    own identical registry whenever a new type is added."""
    model = _STOP_LOSS_INDICATOR_PARAMS_MODELS.get(indicator_type)
    if model is None:
        raise ValueError(f"unknown stop_loss_indicator_type '{indicator_type}'")
    return model.model_validate(raw)


def _validate_stop_loss_config(
    stop_loss_price: Optional[float],
    stop_loss_method: Optional[str],
    stop_loss_interval: Optional[str],
    stop_loss_percent: Optional[float],
    stop_loss_indicator_type: Optional[str],
    stop_loss_indicator_params: Optional[dict],
    trailing_stop_enabled: bool,
) -> None:
    """Shared by ManualPositionCreate (at order placement) and
    StopLossUpdate (attaching/replacing a stop-loss on an already-open
    position) - both offer the identical choice: a flat, fixed
    `stop_loss_price`, OR `stop_loss_method` + its own sibling fields
    (percent/previous_candle/indicator). Raises ValueError, which Pydantic
    turns into a 422 either way. Whether at least one of stop_loss_price/
    stop_loss_method must be present at all is the ONE thing that differs
    between the two callers (optional for a fresh order - no stop-loss at
    all is valid; required for an explicit "set the stop-loss" edit), so
    that check stays in each model's own validator, not here."""
    if stop_loss_method is not None and stop_loss_price is not None:
        raise ValueError("stop_loss_price and stop_loss_method are mutually exclusive - pick one")
    if stop_loss_method is None:
        if trailing_stop_enabled:
            raise ValueError("trailing_stop_enabled requires a stop_loss_method")
        return
    if stop_loss_method in ("percent", "breakeven") and stop_loss_percent is None:
        raise ValueError(f"stop_loss_method='{stop_loss_method}' requires stop_loss_percent")
    # See signal-generation's identical check (app/domain/generation/models.py's
    # validate_stop_loss_fields) - 'breakeven' does nothing without trailing.
    if stop_loss_method == "breakeven" and not trailing_stop_enabled:
        raise ValueError("stop_loss_method='breakeven' requires trailing_stop_enabled=true")
    if stop_loss_method in ("previous_candle", "indicator") and stop_loss_interval is None:
        raise ValueError(f"stop_loss_method='{stop_loss_method}' requires stop_loss_interval")
    if stop_loss_method == "indicator":
        if stop_loss_indicator_type is None or stop_loss_indicator_params is None:
            raise ValueError("stop_loss_method='indicator' requires stop_loss_indicator_type and stop_loss_indicator_params")
        validate_stop_loss_indicator_params(stop_loss_indicator_type, stop_loss_indicator_params)


class ResolvedOrder(BaseModel):
    """What arrives on the orders.resolved Redis stream. No quantity - see
    ExecutionSettings.capital_per_trade/risk_per_trade_pct; execution
    sizes its own positions rather than being told a number.
    stop_loss_method/_interval/_percent/target_percent/trailing_stop_enabled
    are passed through unchanged from the resolved Strategy
    (signal-generation) - execution never calls signal-generation
    directly to get them."""

    signal_id: str
    strategy_id: str
    symbol: str
    exchange: Literal["NSE", "MCX", "CRYPTO"]
    action: Literal["BUY", "SELL"]
    horizon: Literal["intraday", "positional"]
    instrument_type: Literal["spot", "future", "option"]
    segment: Literal["NSE", "MCX", "CRYPTO"]
    strategy: Optional[dict] = None
    price: float
    resolved_at: datetime
    status: str
    stop_loss_method: Optional[Literal["previous_candle", "percent", "indicator", "breakeven"]] = None
    stop_loss_interval: Optional[Literal["1min", "3min", "5min", "15min", "25min", "30min", "60min"]] = None
    stop_loss_percent: Optional[float] = None
    # stop_loss_method='indicator' only - see
    # position_manager.py's _STOP_LOSS_COMPUTE_FUNCS.
    stop_loss_indicator_type: Optional[str] = None
    stop_loss_indicator_params: Optional[dict] = None
    target_percent: Optional[float] = None
    trailing_stop_enabled: bool = False
    # Independent of stop_loss_method/target_percent - a single Condition
    # (signal-engine's Term/Condition shape, untyped dict here since
    # signal-engine already validated it before publishing - same
    # reasoning stop_loss_indicator_params gives) evaluated on every
    # exit-monitor tick, see position_manager.py's app.domain.exit_condition
    # and docs/contracts/resolved-order.schema.json.
    exit_condition: Optional[dict] = None
    # Per-strategy signal-conflict policy, also passed through unchanged
    # from the resolved Strategy - see _resolve_signal_conflicts in
    # position_manager.py.
    duplicate_signal_policy: Literal["skip", "add_position"] = "skip"
    counter_signal_policy: Literal["skip", "close_and_flip"] = "close_and_flip"
    # instrument_type='option' only - see docs/contracts/resolved-order.schema.json.
    option_sl_scope: Optional[Literal["combined", "individual"]] = None
    # Every instrument_type - see docs/contracts/resolved-order.schema.json
    # and position_manager.open_position/option_position_manager.open_option_group.
    fixed_lots: Optional[int] = None
    # segment='NSE'+horizon='positional'+instrument_type='spot' only - see
    # docs/contracts/resolved-order.schema.json and
    # position_manager.open_position/_open_delta_fee_fields.
    use_margin: bool = False
    # Whoever was logged in (systems/accounts) when the Strategy was
    # created - null for one created with no bearer token, or any
    # pre-existing Strategy from before this field existed. See
    # docs/contracts/resolved-order.schema.json's own comment and
    # position_manager.open_position.
    owner_user_id: Optional[str] = None


class ExecutionSettings(BaseModel):
    timezone: str
    # CRYPTO only - a manually configured INR-per-USD rate used to convert
    # capital_per_trade/current_balance (INR) into USD-equivalent before
    # sizing a CRYPTO position (Delta Exchange India prices everything in
    # raw USD) - see docs/architecture.md. None until an admin sets one
    # via PUT /settings - CRYPTO positions reject cleanly rather than
    # sizing against an unconverted number until then.
    usdinr_rate: Optional[float] = None
    # Reminders to review closed manual trades: badges, banner and the inbox to-do. Reviewing itself is always possible.
    review_reminders: bool = True


class ExecutionSettingsUpdate(BaseModel):
    """PUT /settings - all fields optional, only what's provided changes."""

    usdinr_rate: Optional[float] = Field(default=None, gt=0)
    review_reminders: Optional[bool] = None


# The same interval vocabulary the Live Chart's own interval switcher
# offers (manual-trading's LiveChartPanel.tsx INTERVAL_DEFS) - duplicated
# here rather than imported (systems/* self-contained), same reasoning
# every other cross-system-shaped literal in this file already follows.
ChartInterval = Literal["1min", "3min", "5min", "15min", "30min", "60min"]


class EquityPointOut(BaseModel):
    snapshot_date: date
    balance: float
    unrealized_pnl: float
    equity: float
    is_reset_point: bool


class EquityStatsOut(BaseModel):
    """Measured over the CURRENT curve only - from the latest reset marker on
    (a reset starts a new curve). Close-of-day granularity, so max_drawdown_pct
    understates intraday swings."""

    since: date
    baseline: float
    latest_equity: float
    return_pct: float
    peak_equity: float
    max_drawdown_pct: float
    days_tracked: int
    points: int


class DisciplineComponentOut(BaseModel):
    rate: Optional[float] = None  # 0-1; None = no data for this dimension in the window
    trades: int = 0


class DisciplinePlanReviewOut(DisciplineComponentOut):
    before_rate: Optional[float] = None
    after_rate: Optional[float] = None


class DisciplineOutcomeOut(DisciplineComponentOut):
    win_rate: Optional[float] = None  # 0-1
    avg_r: Optional[float] = None


class DisciplineOut(BaseModel):
    """Server-side port of the frontend's discipline score (discipline.ts): four
    weighted components over a rolling window of the last `window_days` days with a
    trade. `score` is None below 5 trades in the window."""

    score: Optional[int] = None
    window_days: int
    window_start: Optional[str] = None
    trade_count: int
    planned: DisciplineComponentOut
    plan_adherence: DisciplineComponentOut
    plan_review: DisciplinePlanReviewOut
    outcome: DisciplineOutcomeOut


class PerformanceStatsOut(BaseModel):
    trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate_pct: Optional[float] = None
    total_pnl: float  # net of charges and slippage where the account applied them
    gross_pnl: float  # before those costs
    total_charges: float
    total_slippage: float
    avg_pnl: Optional[float] = None
    avg_win: Optional[float] = None
    avg_loss: Optional[float] = None
    profit_factor: Optional[float] = None  # None when there are no losses
    avg_r: Optional[float] = None
    best_trade: Optional[float] = None
    worst_trade: Optional[float] = None
    max_consecutive_losses: int


class PerformanceOut(BaseModel):
    segment: Literal["NSE", "MCX", "CRYPTO"]
    scope: Literal["epoch", "all"]
    # Which paper balance these trades belong to: the everyday intraday one or the hard-separate positional one.
    book: Literal["intraday", "positional"] = "intraday"
    # The IST date the counted trades start from (the latest reset marker) when scope='epoch'.
    since: Optional[date] = None
    performance: Optional[PerformanceStatsOut] = None
    discipline: DisciplineOut
    equity: Optional[EquityStatsOut] = None


class PendingOrderCreate(BaseModel):
    """POST /pending-orders - arm a limit order that the SERVER watches, so it works
    with the tab closed and on a phone. `trigger_price` is a level of the
    UNDERLYING's own price (for an option order too: legs are resolved at the
    premium that is live when it fires). The starting side is taken from the live
    price at arm time, never from the client. Paper accounts only."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    symbol: str = Field(min_length=1, max_length=64)  # the logical underlying, e.g. NIFTY
    action: Literal["BUY", "SELL"]
    strategy: Literal["future", "naked", "spread", "credit_spread", "spot"] = "future"
    moneyness: Literal["ITM2", "ITM1", "ATM", "OTM1", "OTM2"] = "ATM"  # options only
    # None only with fire_when_open: the order has no price trigger, so the stop and target are judged against the price when it is armed.
    trigger_price: Optional[float] = Field(default=None, gt=0)
    # A market order placed while the market is closed: it waits and is placed at the latest prices on the first pass after the open.
    fire_when_open: bool = False
    # A spread's own premium stop/target (from the ticket's % of max loss/profit), attached right after it opens.
    combined_stop_loss_price: Optional[float] = None  # not gt=0: a credit spread's combined premium is negative
    combined_target_price: Optional[float] = None
    stop_loss_price: Optional[float] = Field(default=None, gt=0)
    target_price: Optional[float] = Field(default=None, gt=0)
    quantity: Optional[float] = Field(default=None, gt=0)  # None = risk-size at fill
    trend_followed: bool = False
    risk_managed: bool = False
    setup_tag: Optional[str] = Field(default=None, max_length=64)
    confidence: Optional[int] = Field(default=None, ge=1, le=5)
    entry_interval: Optional[str] = Field(default=None, max_length=8)
    # Minutes until it expires unrecognised; None = the server default (24h). Capped by config.
    expires_in_minutes: Optional[int] = Field(default=None, ge=1)
    # False (default): if a position or option group on this instrument is open when the price is hit, the
    # order is cancelled with a reason instead of stacking a second trade. True: add to it deliberately.
    allow_stacking: bool = False
    # 'positional' opens a multi-day SPOT hold on the user's own positional book (strategy must be 'spot'); never squared off at the end of the day.
    horizon: Literal["intraday", "positional"] = "intraday"
    # The plan note this order was armed from ("Trade this plan"): the note then follows the trade it produced.
    source_note_id: Optional[str] = Field(default=None, max_length=36)
    # An option order armed from the Scan ticket remembers the exact legs it showed: a strike per leg and the expiry they came from take
    # precedence over `moneyness`, as for a market order. `notes` is the person's reason for the trade.
    primary_strike: Optional[float] = Field(default=None, gt=0)
    second_strike: Optional[float] = Field(default=None, gt=0)
    expiry: Optional[str] = Field(default=None, max_length=20)
    spread_width: Optional[int] = Field(default=None, ge=1, le=20)
    notes: Optional[str] = Field(default=None, max_length=2000)
    # The chart as planned (drawings, indicators and the entry / stop / target lines), a PNG composed by the page. Kept with the order and attached to
    # the position, as its plan at entry, when the order fills.
    plan_snapshot_png_base64: Optional[str] = None
    # The order-time read, as a market order sends it (see ManualPositionCreate.entry_context); kept until the order fills.
    entry_context: Optional[dict] = None

    @model_validator(mode="after")
    def _check_legs(self) -> "PendingOrderCreate":
        if self.strategy in ("future", "spot") and any(v is not None for v in (self.primary_strike, self.second_strike, self.expiry, self.spread_width)):
            raise ValueError("strikes, an expiry and a spread width only apply to an option order")
        if self.strategy == "naked" and self.second_strike is not None:
            raise ValueError("a naked option has one strike")
        return self

    @model_validator(mode="after")
    def _check_horizon(self) -> "PendingOrderCreate":
        if self.horizon == "positional" and self.strategy == "future":
            raise ValueError("a positional order must be a spot or option order")
        if self.strategy == "spot" and self.horizon != "positional":
            raise ValueError("a spot pending order is positional: set horizon to 'positional'")
        return self

    @model_validator(mode="after")
    def _check_trigger(self) -> "PendingOrderCreate":
        if self.trigger_price is None and not self.fire_when_open:
            raise ValueError("trigger_price is required unless the order waits for the market to open")
        if self.fire_when_open and self.strategy in ("future", "spot"):
            raise ValueError("only an option order can wait for the market to open")
        if (self.combined_stop_loss_price is not None or self.combined_target_price is not None) and self.strategy not in ("spread", "credit_spread"):
            raise ValueError("a combined stop-loss or target only applies to a spread")
        return self


class PendingOrderUpdate(BaseModel):
    """PATCH /pending-orders/{id} - move a waiting order's trigger, stop-loss or target (what dragging its lines on the chart does).
    Only the fields sent change; a level cannot be cleared here (cancel the order and arm it again for that)."""

    trigger_price: Optional[float] = Field(default=None, gt=0)
    stop_loss_price: Optional[float] = Field(default=None, gt=0)
    target_price: Optional[float] = Field(default=None, gt=0)


class PendingOrderOut(BaseModel):
    id: str
    segment: Literal["NSE", "MCX", "CRYPTO"]
    symbol: str
    action: Literal["BUY", "SELL"]
    strategy: Literal["future", "naked", "spread", "credit_spread", "spot"]
    moneyness: Optional[str] = None
    trigger_price: float
    started_above: bool
    stop_loss_price: Optional[float] = None
    target_price: Optional[float] = None
    quantity: Optional[float] = None
    fire_when_open: bool = False
    primary_strike: Optional[float] = None
    second_strike: Optional[float] = None
    expiry: Optional[str] = None
    spread_width: Optional[int] = None
    trend_followed: bool
    risk_managed: bool
    setup_tag: Optional[str] = None
    confidence: Optional[int] = None
    entry_interval: Optional[str] = None
    status: Literal["pending", "triggered", "rejected", "failed", "cancelled", "expired"]
    status_reason: Optional[str] = None
    expires_at: datetime
    created_at: Optional[datetime] = None
    triggered_at: Optional[datetime] = None
    last_price: Optional[float] = None
    last_checked_at: Optional[datetime] = None
    position_id: Optional[str] = None
    option_group_id: Optional[str] = None
    allow_stacking: bool = False
    horizon: Literal["intraday", "positional"] = "intraday"
    source_note_id: Optional[str] = None


class StudyNoteCreate(BaseModel):
    """POST /study-notes - one note from the thoughts-and-plans panel. `context` is the market as the person saw
    it (price, regime, structure, OI, the AI read's bias...), free-form but size-capped; `snapshot_png_base64` is an
    optional chart image (a data URL or bare base64)."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    symbol: str = Field(min_length=1, max_length=64)
    interval: Optional[str] = Field(default=None, max_length=8)
    text: str = Field(min_length=1, max_length=500)  # a thought, not an essay: the panel says so with a counter
    tag: Optional[Literal["plan", "observation", "mistake", "review"]] = None
    context: Optional[dict] = None
    position_id: Optional[str] = Field(default=None, max_length=36)
    option_group_id: Optional[str] = Field(default=None, max_length=36)
    snapshot_png_base64: Optional[str] = None
    # The same chart with only a header (no note text, no AI line), kept for publishing the note as an idea.
    clean_png_base64: Optional[str] = None


class StudyNoteOut(BaseModel):
    id: str
    segment: Literal["NSE", "MCX", "CRYPTO"]
    symbol: str
    interval: Optional[str] = None
    text: str
    tag: Optional[Literal["plan", "observation", "mistake", "review"]] = None
    context: Optional[dict] = None
    position_id: Optional[str] = None
    option_group_id: Optional[str] = None
    has_snapshot: bool = False
    has_clean_snapshot: bool = False
    created_at: Optional[datetime] = None


class StudyNoteInstrumentOut(BaseModel):
    """One instrument the person has written notes on, for the notes history page's instrument list."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    symbol: str
    count: int
    last_at: Optional[datetime] = None


class RequirementOut(BaseModel):
    key: str
    label: str
    required: str
    actual: str
    met: bool
    # The check as numbers for a meter (see track_record.Requirement); absent until there is something to measure.
    value: Optional[float] = None
    target: Optional[float] = None
    higher_is_better: bool = True
    note: Optional[str] = None


class LiveEligibilityOut(BaseModel):
    """Progress toward live trading for one segment: each track-record
    requirement with the required and actual value. `enforced` says whether
    turning live on is actually blocked by it (REQUIRE_PAPER_TRACK_RECORD);
    when false this is informational."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    enforced: bool
    eligible: bool
    requirements: list[RequirementOut]


class EquityHistoryOut(BaseModel):
    segment: Literal["NSE", "MCX", "CRYPTO"]
    days: int
    # Sparse (a day with nothing open and no balance change has no row): consumers forward-fill.
    points: list[EquityPointOut]
    stats: Optional[EquityStatsOut] = None


class AccountOut(BaseModel):
    """One row per segment (NSE/MCX/CRYPTO) - see execution.accounts.
    current_balance moves only on realized P&L (square-off/stop-loss/
    target/manual close), never on open - see docs/architecture.md
    § 'Why paper-trading accounts are per-segment, not per-strategy'."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    starting_balance: float
    current_balance: float
    # current_balance - starting_balance, computed server-side purely for
    # display convenience (the frontend would otherwise compute the exact
    # same subtraction itself). unrealized_pnl is the live mark-to-market
    # sum across this account's own OPEN positions (segment+owner scoped) -
    # see accounts.py's own _unrealized_pnl.
    realized_pnl: float
    unrealized_pnl: float
    capital_per_trade: float
    risk_per_trade_pct: float
    # Manual tab only - see Account.min_reward_risk_ratio's own comment.
    min_reward_risk_ratio: float
    # Manual tab only - see Account.enforce_risk_based_lots's own comment.
    enforce_risk_based_lots: bool
    # CRYPTO and NSE only - a margin multiplier applied to effective_capital
    # before sizing (Delta Exchange India trades perpetual futures on
    # margin; NSE spot uses the same field for BOTH positional MTF -
    # borrowed cash held overnight, with a real interest cost - and
    # intraday MIS margin - no interest, position always flat by end of
    # day). Defaults to 1 (no leverage) - harmlessly present but unused for
    # MCX. See position_manager.open_position/open_manual_position's own
    # sizing branches.
    leverage: float
    # NSE only (both MTF and intraday MIS margin - NOT applied to CRYPTO's
    # own leverage above). Shaves this % off the leveraged effective_capital
    # before sizing - headroom against slippage between the signal/order
    # price and the actual fill price, so a position sized against the
    # leveraged notional doesn't risk exceeding the account's real margin
    # capacity. Default 10 (not 0 - a real account should keep some
    # buffer unless explicitly set to 0). See position_manager.open_position/
    # open_manual_position's own sizing branches.
    leverage_buffer_pct: float
    # NSE MTF only - the manually configured annualized interest rate on
    # the borrowed portion of a leverage > 1 NSE positional position. NULL
    # until set - such a position is REJECTED rather than opened with
    # unmodeled interest cost. See position_manager.open_position.
    mtf_annual_interest_rate_pct: Optional[float] = None
    # The one segment-wide square-off cutoff - any intraday position still
    # OPEN past this local time-of-day gets forcefully closed. NULL means
    # never force-closed (CRYPTO's default - crypto trades 24/7). Used to
    # be a per-Strategy field; moved here since it's a market-hours
    # concept, not a per-strategy one - see docs/architecture.md.
    square_off_time: Optional[time] = None
    # Live-broker-adapter P0/P1 (see docs/architecture.md) - opts THIS
    # account into real Dhan order submission on the Manual tab's spot/
    # future path (app/domain/live_broker.py). Still gated by the
    # platform-wide LIVE_TRADING_KILL_SWITCH env var on top - both must
    # allow it. Defaults false (paper-only). max_order_value/max_daily_loss
    # are optional safety caps, meaningful only once this is true.
    live_trading_enabled: bool
    max_order_value: Optional[float] = None
    max_daily_loss: Optional[float] = None
    # A user's own declared execution timeframe for this segment + its
    # auto-suggested-but-editable higher-timeframe pairing - a personal
    # preference, read by nothing sizing/order-related. NULL until set via
    # "Your account". Feeds the Discipline score's "Timeframe consistency"
    # component (manual-trading's discipline.ts / shell's own copy),
    # compared against each closed trade's own entry_interval.
    default_interval: Optional[ChartInterval] = None
    default_higher_interval: Optional[ChartInterval] = None
    updated_at: datetime


class AccountUpdate(BaseModel):
    """PUT /accounts/{segment} - all fields optional, only what's provided
    changes. Setting starting_balance also re-baselines current_balance to
    the same value (a deliberate re-seed, not just "change the number the
    account started at while keeping today's realized P&L standing" -
    those two can't be pulled apart meaningfully, since current_balance
    only ever moved relative to the OLD starting point). See
    POST /accounts/{segment}/reset for resetting current_balance back to
    whatever starting_balance already is, without changing it."""

    starting_balance: Optional[float] = Field(default=None, gt=0)
    capital_per_trade: Optional[float] = Field(default=None, gt=0)
    risk_per_trade_pct: Optional[float] = Field(default=None, gt=0, le=100)
    min_reward_risk_ratio: Optional[float] = Field(default=None, gt=0)
    enforce_risk_based_lots: Optional[bool] = None
    leverage: Optional[float] = Field(default=None, gt=0)
    leverage_buffer_pct: Optional[float] = Field(default=None, ge=0, lt=100)
    # Explicitly settable back to null (disables NSE MTF leverage>1 orders
    # again) - same model_fields_set-distinguished pattern square_off_time
    # below already uses.
    mtf_annual_interest_rate_pct: Optional[float] = Field(default=None, ge=0)
    # Explicitly settable back to null (never force-close) - unlike most
    # other fields here, None is a real, meaningful value for this one, not
    # just "leave unchanged." Route layer uses model_fields_set (same
    # pattern Strategy.fixed_lots' PATCH handler already uses) to
    # distinguish "omitted" from "explicitly cleared."
    square_off_time: Optional[time] = None
    # Live-broker-adapter P0/P1 - see AccountOut's own comment. None here
    # means "leave unchanged" for live_trading_enabled (a plain bool
    # toggle, same convention enforce_risk_based_lots already uses);
    # max_order_value/max_daily_loss follow square_off_time's own
    # model_fields_set-distinguished pattern instead, since an explicit
    # null IS meaningful for them too (removes the cap, not "unchanged").
    live_trading_enabled: Optional[bool] = None
    max_order_value: Optional[float] = Field(default=None, gt=0)
    max_daily_loss: Optional[float] = Field(default=None, gt=0)
    # Must be true on the request that turns live trading ON (recorded with a
    # timestamp - see app/domain/live_gate.py). Ignored otherwise.
    live_trading_consent: Optional[bool] = None
    # Personal risk guard: refuse a spot/future manual order with no stop-loss.
    # A plain bool toggle (None = leave unchanged).
    require_stop_loss: Optional[bool] = None
    # Net Indian charges (brokerage, STT, ...) into NSE/MCX P&L on close. None = leave unchanged.
    apply_charges: Optional[bool] = None
    # Slippage in basis points on market-type fills, netted on close. 0 = off. None = leave unchanged.
    slippage_bps: Optional[float] = Field(default=None, ge=0, le=500)
    # NULL is meaningful here too (clears a previously-set default, rather
    # than "leave unchanged") - same model_fields_set-distinguished pattern
    # square_off_time above already uses.
    default_interval: Optional[ChartInterval] = None
    default_higher_interval: Optional[ChartInterval] = None


class StrategyAccountOut(BaseModel):
    """Optional per-strategy override of a segment's shared account - see
    execution.strategy_accounts. Deliberately no leverage/square_off_time
    (see that table's own comment) - those always come from AccountOut for
    the same segment, never overridden here."""

    strategy_id: str
    segment: Literal["NSE", "MCX", "CRYPTO"]
    starting_balance: float
    current_balance: float
    # See AccountOut's own identical pair - same meaning, scoped to this
    # strategy's own OPEN positions (strategy_id, not owner/segment).
    realized_pnl: float
    unrealized_pnl: float
    capital_per_trade: float
    risk_per_trade_pct: float
    # Live-broker-adapter P3 item 14 (see docs/architecture.md) - the ONLY
    # way an automated Strategy-driven signal can ever place a real order:
    # the platform-wide shared account (execution.accounts, user_id NULL)
    # has no such field at all and can never go live. live_trading_user_id
    # is whose own BYO Dhan credentials execute this strategy's real
    # orders - None until explicitly set via PUT.
    live_trading_user_id: Optional[str] = None
    live_trading_enabled: bool
    max_order_value: Optional[float] = None
    max_daily_loss: Optional[float] = None
    updated_at: datetime


class StrategyAccountCreate(BaseModel):
    """POST /accounts/strategy/{strategy_id} - segment isn't editable
    afterward (same reasoning Account's own segment PK isn't), so it's
    required here and absent from StrategyAccountUpdate below. Live-
    trading fields aren't settable at creation - opted into afterward via
    PUT, same as every other account here (a fresh row is always
    paper-only until someone deliberately changes that)."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    starting_balance: float = Field(gt=0)
    capital_per_trade: float = Field(gt=0)
    risk_per_trade_pct: float = Field(gt=0, le=100)


class StrategyAccountUpdate(BaseModel):
    """PUT /accounts/strategy/{strategy_id} - same shape as AccountUpdate
    minus leverage/square_off_time (not fields on this table at all).
    Doesn't touch current_balance - see the /reset route for that.
    live_trading_user_id/max_order_value/max_daily_loss follow
    AccountUpdate's own model_fields_set-distinguished nullable pattern
    (an explicit null clears the field, omitting it leaves it unchanged);
    live_trading_enabled is a plain bool toggle like Account's own -
    the route enforces DB's own "live_trading_enabled requires
    live_trading_user_id" constraint with a clean 422 before it ever
    reaches the DB CHECK."""

    capital_per_trade: Optional[float] = Field(default=None, gt=0)
    risk_per_trade_pct: Optional[float] = Field(default=None, gt=0, le=100)
    live_trading_user_id: Optional[str] = None
    live_trading_enabled: Optional[bool] = None
    max_order_value: Optional[float] = Field(default=None, gt=0)
    max_daily_loss: Optional[float] = Field(default=None, gt=0)
    # Must be true on the request that turns live trading ON (recorded with a
    # timestamp - see app/domain/live_gate.py). Ignored otherwise.
    live_trading_consent: Optional[bool] = None


class ChecklistItemOut(BaseModel):
    """One row of execution.checklist_items - see infra/postgres/init/
    02-execution.sql's own comment on that table."""

    id: str
    label: str
    phase: Literal["plan", "review", "day"]
    # Empty = every segment - see that column's own comment.
    segments: list[Literal["NSE", "MCX", "CRYPTO"]]
    sort_order: int
    active: bool


class ChecklistItemCreate(BaseModel):
    """POST /checklist-items - sort_order defaults to sort after every
    existing item IN THE SAME PHASE (computed in the route, not here) when
    omitted."""

    label: str = Field(min_length=1)
    phase: Literal["plan", "review", "day"] = "plan"
    segments: list[Literal["NSE", "MCX", "CRYPTO"]] = []
    sort_order: Optional[int] = None


class ChecklistItemUpdate(BaseModel):
    """PUT /checklist-items/{id} - all fields optional, only what's
    provided changes. `active=false` hides an item from future trades'
    checklists without deleting it (past trades' plan_checklist/
    review_checklist snapshots are unaffected either way - see those
    columns' own comments). `segments`, if provided at all (even `[]`,
    meaning "clear back to every segment"), replaces the existing list
    wholesale - there's no meaningful "unset" state distinct from `[]` to
    preserve, unlike e.g. Strategy.fixed_lots."""

    label: Optional[str] = Field(default=None, min_length=1)
    phase: Optional[Literal["plan", "review", "day"]] = None
    segments: Optional[list[Literal["NSE", "MCX", "CRYPTO"]]] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None


class ChecklistAnswer(BaseModel):
    """One item of ManualPositionCreate/ManualOptionPositionCreate's own
    plan_checklist, ReviewSubmit's own checklist, or DailyChecklistSubmit's
    own answers - a full {label, checked} SNAPSHOT of one
    execution.checklist_items row at order/review/day-submission time, not
    a reference by id - see those fields' own comments for why. `label` is
    trusted as sent by the frontend (which always renders from a fresh
    GET /checklist-items first) - validate_plan_checklist
    (position_manager.py) only checks the COUNT against currently-active
    'plan'-phase items and that every `checked` is true, not that labels
    match verbatim; ReviewSubmit.checklist ('review'-phase) and
    DailyChecklistSubmit.answers ('day'-phase) aren't count/all-checked
    validated at all - see those fields' own comments."""

    label: str
    checked: bool


class DailyChecklistSubmit(BaseModel):
    """PUT /daily-checklist - upserts today's (server-computed date,
    `segment`) row. `answers` (plain {label, checked} - same shape as
    ChecklistAnswer, no per-item notes) isn't count/all-checked validated
    against the currently-active 'day'-phase items scoped to `segment`
    (same "record honestly" reasoning as ReviewSubmit.checklist) -
    submitting at all is what clears position_manager.
    find_missing_daily_checklist's gate for this segment for the rest of
    today. `notes`: ONE free-text observation for the whole submission,
    not per item - see execution.daily_checklist_log's own comment."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    answers: list[ChecklistAnswer] = []
    notes: Optional[str] = None


class DailyChecklistOut(BaseModel):
    """GET /daily-checklist response - `answers`/`submitted_at` are None
    when nothing has been submitted yet today for this segment (the gate
    is still active in that case)."""

    log_date: date
    segment: Literal["NSE", "MCX", "CRYPTO"]
    answers: Optional[list[ChecklistAnswer]] = None
    notes: Optional[str] = None
    submitted_at: Optional[datetime] = None


class TradingSessionOut(BaseModel):
    """Response shape for POST /trading-sessions/check-in, /check-out,
    and GET /trading-sessions - one row per session INSTANCE (a
    (log_date, segment) can have several - see execution.trading_sessions'
    own comment). `checked_out_at` None means this session is still
    open."""

    id: str
    log_date: date
    segment: Literal["NSE", "MCX", "CRYPTO"]
    checked_in_at: datetime
    checked_out_at: Optional[datetime] = None


class ReviewSubmit(BaseModel):
    """PUT /positions/{id}/review and PUT /option-groups/{id}/review - the
    Complete step of the discipline checklist, submitted once a manual
    trade closes. `violation`: did this trade deviate from its own plan
    checklist - required `notes` when true. `accepted_loss`: the "I accept
    this loss" acknowledgement - the route computes the trade's actual
    outcome from its own pnl (never trusts a client-supplied label) and
    rejects with a 422 if pnl < 0 and this isn't set. `checklist`: the
    'review'-phase items (self-assessed execution fidelity - e.g. "stayed
    per plan, not adjusted mid-trade") as a {label, checked} snapshot,
    same shape as plan_checklist - deliberately NOT required to be fully
    checked or even present (unlike plan_checklist): an unchecked item
    here IS the useful signal ("I didn't actually do this"), not something
    to gate on."""

    violation: bool
    notes: Optional[str] = None
    accepted_loss: bool = False
    checklist: list[ChecklistAnswer] = []

    @model_validator(mode="after")
    def _check_notes_on_violation(self) -> "ReviewSubmit":
        if self.violation and not (self.notes and self.notes.strip()):
            raise ValueError("notes are required when violation=true")
        return self


class ManualPositionCreate(BaseModel):
    """POST /positions/manual - the Manual tab (signal-generation's
    frontend), spot/future only. Deliberately not a ResolvedOrder - see
    open_manual_position's docstring.

    Two mutually exclusive ways to protect the position: a flat
    `stop_loss_price` (fixed at entry, no re-anchoring - the original
    "enter SL manually" case), OR `stop_loss_method` + its own sibling
    fields (percent/previous_candle/indicator - same shape Strategy-driven
    orders already carry via ResolvedOrder, now reachable from the Manual
    tab too). `trailing_stop_enabled` only means something alongside a
    stop_loss_method - see position_manager._evaluate_exits for how it
    re-anchors (only tightening, never loosening) on each exit-monitor
    tick, exactly like a Strategy's own trailing stop."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    symbol: str
    action: Literal["BUY", "SELL"]
    instrument_type: Literal["spot", "future"]
    price: float = Field(gt=0)
    # Which of ManualTab.tsx's two entry modes placed this trade - stored
    # as-is for future performance review (see execution.positions.order_type's
    # own comment), never used to change how `price` itself is treated here:
    # by the time this reaches the route, ManualTab.tsx has already
    # resolved a concrete price either way (a fresh live LTP for 'market',
    # the caller-typed trigger for 'limit').
    order_type: Literal["market", "limit"] = "market"
    # Bypasses auto-sizing entirely when given - same precedence pattern
    # as Strategy.fixed_lots in open_position. Number of LOTS,
    # not raw underlying units - a no-op distinction for spot (lot_size is
    # always 1 there) but real for future (e.g. CRYPTO BTCUSD lot_size=
    # 0.001) - see open_manual_position's own comment at the multiply.
    # Omitted + stop_loss_price set -> open_manual_position risk-sizes it
    # (compute_risk_based_quantity), which is what the Live Chart panel's
    # "Risk managed" mode relies on.
    quantity: Optional[float] = Field(default=None, gt=0)
    stop_loss_price: Optional[float] = Field(default=None, gt=0)
    # Independent flat take-profit on the underlying's own price - written
    # straight to positions.target_price and honoured by the SAME
    # exit-monitor (_evaluate_exits / square_off_due_positions) every
    # Strategy-driven position's target already uses. The Live Chart
    # panel's Target field for a spot/future order. Its side is validated
    # against `action`/`price` below.
    target_price: Optional[float] = Field(default=None, gt=0)
    # Live Chart trade panel discipline flags (see execution.positions'
    # own columns) - which of the panel's two modes was active. None from
    # any other caller.
    trend_followed: Optional[bool] = None
    risk_managed: Optional[bool] = None
    # What the ticket showed at order time (regime, trend, ADX), kept for the post-trade review. Free-form keys are dropped server-side.
    entry_context: Optional[dict] = None
    # Structured trade journal set at order time - setup_tag from
    # manualOrder.ts's SETUP_TAGS, confidence a 1-5 self-rating. Both
    # editable later via PUT /positions/{id}/tags. Feed Trading Performance.
    setup_tag: Optional[str] = Field(default=None, max_length=40)
    confidence: Optional[int] = Field(default=None, ge=1, le=5)
    # Free-text reason captured at order time, alongside setup_tag - written straight to
    # positions.notes (the same column PUT /positions/{id}/notes edits later), so a person can say
    # WHY beyond picking a category. Optional; None leaves notes unset.
    notes: Optional[str] = Field(default=None, max_length=2000)
    # This fill came from the Intraday SuperTrend auto-trader (AutoTradePanel),
    # not a discretionary decision - open_manual_position records it on the
    # row so the Discipline score can exclude it. None/False from every
    # other caller.
    auto_traded: bool = False
    # The Live Chart's own chart interval at the moment this was placed -
    # a pure journal label like order_type above, never read by any
    # sizing/order logic. Feeds the Discipline score's "Timeframe
    # consistency" component against the account's own default_interval/
    # default_higher_interval (see AccountOut). None from any other caller.
    entry_interval: Optional[ChartInterval] = None
    stop_loss_method: Optional[Literal["previous_candle", "percent", "indicator", "breakeven"]] = None
    stop_loss_interval: Optional[Literal["1min", "3min", "5min", "15min", "25min", "30min", "60min"]] = None
    stop_loss_percent: Optional[float] = Field(default=None, gt=0)
    stop_loss_indicator_type: Optional[str] = None
    stop_loss_indicator_params: Optional[dict] = None
    trailing_stop_enabled: bool = False
    # Per-position override of the segment's own execution.accounts.
    # square_off_time - omitted (the normal case) means this position
    # inherits the segment default exactly as before. Given explicitly,
    # it takes precedence for THIS position only - the segment default
    # itself (and every other position already open) is untouched. Lets a
    # position be squared off ahead of a segment's own cutoff (e.g. MCX's
    # 18:00 volatility-regime change, well before its 22:00-ish full
    # close) while still allowing new positions after that time - see
    # docs/architecture.md § "Square-off redesign" for why this is
    # per-position and not a second segment-wide setting.
    square_off_time: Optional[time] = None
    # Trade discipline checklist (see ChecklistAnswer above) - the row's
    # own snapshot of every currently-active execution.checklist_items row
    # and whether it was checked. validate_plan_checklist (position_
    # manager.py) rejects with a 422 unless every one is checked and the
    # count matches what's currently active - enforced at the route layer,
    # not here, since it needs a DB query. An empty list is valid input
    # (some users delete every 'plan' item) - validate_plan_checklist
    # passes it when there are no active 'plan' items either.
    plan_checklist: list[ChecklistAnswer] = []
    # 'positional' = a multi-day hold on the user's own positional book (own balance, never squared off at the end of the day).
    # Spot only and paper only: see _check_positional.
    horizon: Literal["intraday", "positional"] = "intraday"
    # The plan note this trade was placed from ("Trade this plan"): once the position opens, the note follows it.
    source_note_id: Optional[str] = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _check_positional(self) -> "ManualPositionCreate":
        if self.horizon == "positional" and self.instrument_type != "spot":
            raise ValueError("a positional trade must be spot")
        return self

    @model_validator(mode="after")
    def _check_stop_loss_config(self) -> "ManualPositionCreate":
        _validate_stop_loss_config(
            self.stop_loss_price,
            self.stop_loss_method,
            self.stop_loss_interval,
            self.stop_loss_percent,
            self.stop_loss_indicator_type,
            self.stop_loss_indicator_params,
            self.trailing_stop_enabled,
        )
        return self

    @model_validator(mode="after")
    def _check_protective_prices_side(self) -> "ManualPositionCreate":
        # A flat stop-loss / target on the wrong side of entry would fire
        # (or size) nonsensically - reject at the edge rather than open a
        # doomed position. Only checks a flat stop_loss_price; a
        # method-based stop is resolved later against live candles and
        # can't be side-checked here.
        if self.action == "BUY":
            if self.stop_loss_price is not None and self.stop_loss_price >= self.price:
                raise ValueError(f"stop_loss_price ({self.stop_loss_price}) must be below entry ({self.price}) for a BUY")
            if self.target_price is not None and self.target_price <= self.price:
                raise ValueError(f"target_price ({self.target_price}) must be above entry ({self.price}) for a BUY")
        else:
            if self.stop_loss_price is not None and self.stop_loss_price <= self.price:
                raise ValueError(f"stop_loss_price ({self.stop_loss_price}) must be above entry ({self.price}) for a SELL")
            if self.target_price is not None and self.target_price >= self.price:
                raise ValueError(f"target_price ({self.target_price}) must be below entry ({self.price}) for a SELL")
        return self

    @model_validator(mode="after")
    def _check_segment_instrument_type(self) -> "ManualPositionCreate":
        # CRYPTO (Delta Exchange India) and MCX have no cash/spot market on
        # this platform's providers - see position_manager.open_position's
        # identical CRYPTO-sizing comment. 'spot' here used to size at
        # lot_size=1 (one full raw-price underlying unit), permanently
        # unaffordable for CRYPTO's fractional-lot perpetuals. Mirrors
        # signal-generation's validate_segment_instrument_type for
        # Strategy-driven orders - this is the Manual tab's equivalent
        # entry point, which bypasses signal-generation entirely.
        if self.segment in ("CRYPTO", "MCX") and self.instrument_type == "spot":
            raise ValueError(f"segment='{self.segment}' has no spot market - use instrument_type='future' (or place an option order instead)")
        return self


class ManualOptionPositionCreate(BaseModel):
    """POST /option-groups/manual - the Manual tab (signal-generation's
    frontend), option orders. Deliberately not a ResolvedOrder, same
    reasoning as ManualPositionCreate above - and deliberately NOT routed
    through an auto-provisioned Strategy either (the pre-2026-08-14 design)
    - see open_manual_option_group's docstring. No price field: option
    legs are always priced off a live quote at open time, never a
    caller-supplied price (mirrors open_option_group, which never reads
    order.price for leg pricing either)."""

    segment: Literal["NSE", "MCX", "CRYPTO"]
    symbol: str  # the logical underlying (e.g. "NIFTY", "GOLDM", "BTCUSD"), not a leg's own symbol
    action: Literal["BUY", "SELL"]
    # 'spread' = a debit spread (bull_call_spread/bear_put_spread - pays a
    # net premium). 'credit_spread' = the net-credit counterpart
    # (bull_put_spread/bear_call_spread - receives a net premium, sized by
    # max loss instead of cost - see option_position_manager's
    # _spread_sizing_basis).
    option_position_style: Literal["spread", "naked", "credit_spread"] = "spread"
    option_strike_moneyness: Literal["ITM2", "ITM1", "ATM", "OTM1", "OTM2"] = "ATM"
    # Optional override - omitted means open_manual_option_group picks the nearest
    # currently-tradeable expiry itself, matching the pre-2026-08-14 Strategy-mediated path's own
    # always-nearest behavior (no Expiry dropdown in the frontend at all until 2026-09-30, when
    # the Scan page's leg table got one back - other callers, e.g. TradePage's own option ticket,
    # still omit it and get the silent default). A caller-supplied value is still validated
    # against a live GET /options/expiries call in open_manual_option_group, not just
    # format-checked here.
    expiry: Optional[str] = None
    # Overrides the short/protection leg's own distance (in strikes) from
    # the primary leg - omitted (the normal case) means
    # option_templates.py's own SPREAD_WIDTH_STRIKES default. Ignored for
    # option_position_style='naked' (no second leg to place). Superseded
    # entirely by second_strike below when that's also given.
    spread_width: Optional[int] = Field(default=None, ge=1)
    # An explicit strike per leg (the Scan page's leg table, once it has the real chain) - each
    # overrides option_strike_moneyness/spread_width entirely for its own leg. second_strike is
    # ignored for option_position_style='naked' (no second leg). Rejected (422, via
    # OptionLegPreviewError's route mapping / _reject_manual_group's own reason text) if the named
    # strike isn't actually in the resolved chain - see option_templates.py's
    # _resolve_primary_index/_resolve_second_index.
    primary_strike: Optional[float] = Field(default=None, gt=0)
    second_strike: Optional[float] = Field(default=None, gt=0)
    sl_scope: Literal["combined", "individual"] = "combined"
    # Bypasses auto-sizing entirely when given - same precedence pattern
    # as Strategy.fixed_lots in open_option_group.
    option_fixed_lots: Optional[float] = Field(default=None, gt=0)
    # Trade discipline checklist - see ManualPositionCreate.plan_checklist's
    # own comment, identical meaning here (empty list valid, same reasoning).
    plan_checklist: list[ChecklistAnswer] = []
    # Which of ManualTab.tsx's two entry modes placed this trade - see
    # ManualPositionCreate.order_type's own comment. Means the same thing
    # here despite there being no caller-supplied `price` field above:
    # the Limit field is always a SPOT trigger (wait until the underlying
    # crosses it, then resolve legs at whatever premium is live then),
    # never the option's own premium.
    order_type: Literal["market", "limit"] = "market"
    # Per-position override of the segment's own square_off_time - see
    # ManualPositionCreate.square_off_time's own comment, identical
    # meaning here (applied to the group and every one of its legs).
    square_off_time: Optional[time] = None
    # Live Chart trade panel discipline flags (see execution.option_
    # position_groups' own columns) - which of the panel's two modes was
    # active. None from any other caller. The panel's Target/SL for an
    # option order are set via PUT /option-groups/{id}/spot-target and
    # /spot-stop-loss after create, not on this payload.
    trend_followed: Optional[bool] = None
    risk_managed: Optional[bool] = None
    entry_context: Optional[dict] = None  # see ManualPositionCreate
    # Structured trade journal set at order time - see ManualPositionCreate.
    setup_tag: Optional[str] = Field(default=None, max_length=40)
    confidence: Optional[int] = Field(default=None, ge=1, le=5)
    # See ManualPositionCreate.notes's own comment - written to option_position_groups.notes.
    notes: Optional[str] = Field(default=None, max_length=2000)
    # See ManualPositionCreate.auto_traded's own comment.
    auto_traded: bool = False
    # A multi-day hold: skips the intraday-window check and is never squared off at the end of the day.
    positional: bool = False
    # See ManualPositionCreate.entry_interval's own comment.
    entry_interval: Optional[ChartInterval] = None


class StopLossUpdate(BaseModel):
    """PUT /positions/{id}/stop-loss and PUT /option-groups/{id}/stop-loss.
    option-groups only ever uses the flat `stop_loss_price` form (no
    trailing/indicator concept exists for options yet - see
    open_option_group's own 'percent'-only stop-loss) - its route reads
    only that field, the rest are simply ignored there.

    For positions, the same choice ManualPositionCreate offers at order
    placement time is offered again here, for attaching (or replacing) a
    trailing stop-loss AFTER a position is already open - a flat
    `stop_loss_price` (fixed, clears any previously-armed trailing
    method), OR `stop_loss_method` + its own sibling fields (percent/
    previous_candle/indicator). Unlike ManualPositionCreate, at least one
    of the two must be given here - this endpoint's whole purpose is
    setting a stop-loss, not optionally skipping it."""

    stop_loss_price: Optional[float] = Field(default=None, gt=0)
    stop_loss_method: Optional[Literal["previous_candle", "percent", "indicator", "breakeven"]] = None
    stop_loss_interval: Optional[Literal["1min", "3min", "5min", "15min", "25min", "30min", "60min"]] = None
    stop_loss_percent: Optional[float] = Field(default=None, gt=0)
    stop_loss_indicator_type: Optional[str] = None
    stop_loss_indicator_params: Optional[dict] = None
    trailing_stop_enabled: bool = False
    # The chart interval the person is trading on - the ATR a "tight trail" is judged against is taken at this interval.
    # Optional: without it the judgement uses 15min.
    atr_interval: Optional[Literal["1min", "3min", "5min", "15min", "25min", "30min", "60min"]] = None
    note: Optional[str] = Field(default=None, max_length=500)  # why the stop moved: optional, kept on the trade's timeline

    @model_validator(mode="after")
    def _check_stop_loss_config(self) -> "StopLossUpdate":
        if self.stop_loss_price is None and self.stop_loss_method is None:
            raise ValueError("must supply either stop_loss_price or stop_loss_method")
        _validate_stop_loss_config(
            self.stop_loss_price,
            self.stop_loss_method,
            self.stop_loss_interval,
            self.stop_loss_percent,
            self.stop_loss_indicator_type,
            self.stop_loss_indicator_params,
            self.trailing_stop_enabled,
        )
        return self


class TargetUpdate(BaseModel):
    """PUT /positions/{id}/target - moves an already-open spot/futures
    position's take-profit, the sibling of StopLossUpdate. Same side rule
    ManualPositionCreate applies at order time, checked against the
    position's own entry price in update_target (the model does not know
    it). A real spot/futures price is always positive, hence gt=0 - NOT
    reused for the option-group combined target (see CombinedTargetUpdate
    below), whose price can legitimately be negative."""

    target_price: float = Field(gt=0)
    note: Optional[str] = Field(default=None, max_length=500)  # why the target moved: optional, kept on the trade's timeline


class CombinedStopLossUpdate(BaseModel):
    """PUT /option-groups/{id}/stop-loss's own shape - deliberately NOT StopLossUpdate (shared
    with spot/future positions, where a stop price must be positive - a real market price never
    isn't). A COMBINED option premium can legitimately be negative: a credit spread's net_debit
    (its own entry combined price) is negative by construction (see option_position_manager's
    _spread_sizing_basis), and a stop/target computed as a fraction of its own max loss/profit
    stays in that same negative range - see ScanOptionBias.tsx's stopPct/targetPct. No
    stop_loss_method/trailing concept exists for options (open_option_group's own
    'percent'-only stop-loss, set once at open) - just the one flat field."""

    stop_loss_price: float


class CombinedTargetUpdate(BaseModel):
    """PUT /option-groups/{id}/target's own shape - CombinedStopLossUpdate's identical reasoning
    for why this is its own model rather than reusing TargetUpdate's gt=0. An option group's
    SPOT-price target is the separate SpotTargetUpdate; this is the COMBINED-premium one,
    sl_scope='combined' groups only - see update_group_target."""

    target_price: float


class SquareOffTimeUpdate(BaseModel):
    """PUT /positions/{id}/square-off-time and PUT /option-groups/{id}/
    square-off-time - edits an already-open position's/group's own
    square_off_time (see ManualPositionCreate.square_off_time's own
    comment for what this means). `None` clears the override back to
    "never force-closed by this row's own value" - NOT back to the
    segment's current default, since that was already baked in at open
    time and this endpoint has no way to distinguish "explicitly want no
    time cutoff at all" from "want the segment default"; re-open the
    position to pick up a changed segment default instead."""

    square_off_time: Optional[time] = None


class SpotStopLossUpdate(BaseModel):
    """PUT /option-groups/{id}/spot-stop-loss - a stop expressed on the
    underlying's own price, independent of StopLossUpdate above (which
    only ever moves the combined-PREMIUM stop) - see
    option_position_manager.py's update_group_spot_stop_loss/
    _evaluate_option_group_exits. No trailing/method variants, same
    flat-price-only scope StopLossUpdate has for options."""

    spot_stop_loss_price: float = Field(gt=0)
    atr_interval: Optional[Literal["1min", "3min", "5min", "15min", "25min", "30min", "60min"]] = None


class AutoTrailUpdate(BaseModel):
    """PUT /positions/{id}/auto-trail and PUT /option-groups/{id}/auto-trail - the one-tap auto-trail (discipline v2): once
    price is one initial risk in profit the stop moves to breakeven, then trails `multiple` x ATR behind price, at the chart
    `interval` the person trades on. `enabled=false` switches it off and leaves a plain stop at its current price."""

    enabled: bool = True
    interval: Literal["1min", "3min", "5min", "15min", "25min", "30min", "60min"] = "15min"
    multiple: float = Field(default=1.5, ge=0.5, le=5)


class SpotTargetUpdate(BaseModel):
    """PUT /option-groups/{id}/spot-target - a take-profit expressed on the
    underlying's own price, the sibling of SpotStopLossUpdate above and
    checked the same way in _evaluate_option_group_exits (whichever of
    spot stop / spot target / premium stop / premium target trips first
    closes the group). The Live Chart trade panel's Target field for an
    option order."""

    spot_target_price: float = Field(gt=0)


class OptionLegPreviewLeg(BaseModel):
    action: Literal["BUY", "SELL"]
    option_type: Literal["CE", "PE"]
    strike: float
    expiry: str
    # Live per-leg premium, best-effort (see preview_option_legs's own docstring) - None when
    # the caller didn't ask for quotes, or the quote lookup itself failed.
    premium: Optional[float] = None


class OptionLegPreview(BaseModel):
    """GET /option-groups/preview-legs - the legs a real POST /option-groups/manual with the
    same params would use, without placing anything. Backs the Scan page's bias-driven
    option-strategy panel (see option_position_manager.preview_option_legs's own docstring).
    security_id (present on the underlying leg dicts) is deliberately not carried through -
    this is a display-only preview, not something a caller re-submits verbatim."""

    strategy_type: str
    expiry: str
    legs: list[OptionLegPreviewLeg]


class NotesUpdate(BaseModel):
    """PUT /positions/{id}/notes and PUT /option-groups/{id}/notes - a
    free-text journal comment on a manual trade, shown and edited from the
    Live Chart panel's History list so a trade can be reviewed later.
    Editable any number of times, on an OPEN or CLOSED row. Distinct from
    ReviewSubmit's review_notes (the one-time gated review writeup). An
    empty string clears the note."""

    notes: str = Field(default="", max_length=2000)


class TradeTagsUpdate(BaseModel):
    """PUT /positions/{id}/tags and PUT /option-groups/{id}/tags - edit the
    structured trade journal (setup_tag / confidence) after the fact, from
    the Live Chart panel's History list. A partial update: only the fields
    present in the request body are changed. `setup_tag: ""` clears the
    tag; confidence stays 1-5 (no clear)."""

    setup_tag: Optional[str] = Field(default=None, max_length=40)
    confidence: Optional[int] = Field(default=None, ge=1, le=5)
    # Discipline v2: how the person felt after a loss or an early exit. "" clears it.
    emotion_tag: Optional[Literal["calm", "fearful", "greedy", "fomo", ""]] = None
    # Post-trade review by cause: the confirmed mistake tags (slugs from app/domain/trade_review.py; [] clears) and/or clean=true. The root
    # cause is derived on the server: the earliest level among the tags, or 'clean'.
    mistake_tags: Optional[list[str]] = None
    clean: Optional[bool] = None


class AdminResetAllConfirm(BaseModel):
    """POST /admin/reset-all - a literal, exact-match confirmation string
    (not just a boolean) so this can't be triggered by a fat-fingered or
    scripted `{"confirm": true}`-shaped call reusing some other endpoint's
    body shape. See reset_all_accounts_and_trades's own docstring for what
    this actually deletes/resets."""

    confirm: str

    @model_validator(mode="after")
    def _check_confirm(self) -> "AdminResetAllConfirm":
        if self.confirm != "RESET":
            raise ValueError("confirm must be exactly 'RESET'")
        return self


class DisciplineCheckOut(BaseModel):
    key: str
    category: str
    emotion: str
    score: float  # 0-1
    mistake: Optional[str] = None


class WhatIfOut(BaseModel):
    """After an early exit: how much further price went in the trade's favour that day."""

    extra_r: float
    target_reached: Optional[bool] = None


class DisciplineTradeOut(BaseModel):
    id: str
    kind: str  # position | group
    symbol: str
    action: str
    exit_time: datetime
    exit_reason: Optional[str] = None
    exit_kind: Optional[str] = None  # target, clean_stop, rule_trail, tight_trail, early_exit, ...
    planned_rr: Optional[float] = None
    exit_r: Optional[float] = None
    score: Optional[int] = None
    pnl: Optional[float] = None
    mistakes: list[str] = []
    flags: list[str] = []
    checks: list[DisciplineCheckOut] = []
    what_if: Optional[WhatIfOut] = None
    emotion_tag: Optional[str] = None
    needs_emotion: bool = False


class DisciplineCoachingOut(BaseModel):
    mistake: Optional[str] = None
    emotion: Optional[str] = None
    count: int = 0
    line: str


class CredentialOut(BaseModel):
    """One micro-credential: a habit rewarded over a run of trades, with Bronze/Silver/Gold levels. Motivation only - it is not
    connected to the live-trading gate."""

    key: str
    label: str
    blurb: str
    unit: str
    count: int
    level: Optional[str] = None
    next_level: Optional[str] = None
    next_at: Optional[int] = None
    best_count: int = 0
    best_level: Optional[str] = None
    lapsed: bool = False
    available: bool = True
    detail: Optional[str] = None


class DisciplineV2Out(BaseModel):
    """Discipline v2: a behaviour score over the last 20 closed manual trades, split into greed, fear and patience. `score` is
    None below 5 trades. Never a function of profit."""

    segment: str
    scope: str
    score: Optional[int] = None
    trade_count: int
    emotions: dict[str, Optional[int]]
    categories: dict[str, Optional[int]]
    mistakes: dict[str, int]
    week_mistakes: dict[str, int]
    target_and_stop_moved: int = 0
    emotion_counts: dict[str, int] = {}
    needs_emotion: int = 0
    coaching: Optional[DisciplineCoachingOut] = None
    credentials: list[CredentialOut] = []
    trades: list[DisciplineTradeOut]


class PretradeOut(BaseModel):
    """GET /discipline/{segment}/today - what the order ticket needs to know before an order is placed, by the same rules the
    discipline score uses. Nothing here blocks an order."""

    segment: str
    symbol: str
    cooldown_minutes_left: int
    cooldown_minutes: int
    trades_today: int
    trade_cap: int
    loss_limit: Optional[float] = None
    lost_today: float
    loss_room: Optional[float] = None
    off_window: bool
