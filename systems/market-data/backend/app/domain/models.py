from datetime import date, datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Quote(BaseModel):
    exchange: str
    symbol: str
    ltp: float
    provider: str


class BatchQuoteRequest(BaseModel):
    exchange: str
    symbols: list[str]
    # Prefer the live tick feed (see app/domain/live_quotes.py): for a caller that needs the price NOW, not the next rate-limited REST answer.
    # Falls back to the ordinary quote for whatever the feed does not hold fresh, and is ignored for a person's own keys.
    live: bool = False
    # With `live`: also report each symbol's low and high over this many seconds, so a touch between two polls is not lost.
    range_seconds: Optional[float] = Field(default=None, gt=0, le=60)


class BatchQuoteResponse(BaseModel):
    exchange: str
    provider: str
    prices: dict[str, float]  # symbol -> ltp; missing symbols were unresolvable/unavailable
    ranges: dict[str, tuple[float, float]] = {}  # symbol -> (low, high), only when range_seconds was asked for


class FeedSubscribeRequest(BaseModel):
    """POST /dhan/feed/subscribe body - see app/providers/dhan_feed.py."""

    exchange: str
    symbol: str


class DhanCredentialsUpdate(BaseModel):
    """PUT /dhan/credentials body - the UI's 'Data provider keys' form, see
    app/providers/dhan.py's set_manual_credentials."""

    client_id: str = Field(min_length=1)
    access_token: str = Field(min_length=1)


class ProviderStatus(BaseModel):
    provider: str
    symbol_count: int
    last_synced_at: Optional[str] = None


class Candle(BaseModel):
    """One *completed* intraday candle for a symbol at a given interval.
    See app/providers/dhan.py get_previous_candle (single most recent)
    and get_candle_history (a caller-supplied range) for the two ways
    these get produced."""

    exchange: str
    symbol: str
    interval: str
    open: float
    high: float
    low: float
    close: float
    # Total traded quantity within this bar - Dhan's charts/intraday response
    # already includes it, just wasn't being extracted before signal-generation's
    # multi-condition rules (app/domain/multi_condition.py there) needed a
    # volume-vs-its-own-SMA condition type. Summed across the 1min bars an
    # aggregated (non-native) interval buckets together - see
    # providers/dhan.py's _aggregate_candles.
    volume: float
    timestamp: str  # ISO-8601, the candle's start time
    provider: str


class DataAvailability(BaseModel):
    """Backs GET /candles/history's sibling GET /candles/availability -
    what the signal-generation backtest form shows so a user doesn't pick
    a date range that's guaranteed to fail or silently return partial
    data. The two providers have genuinely different constraints, so only
    one of the two optional fields is ever populated for a given exchange:

    - Dhan (NSE/MCX): a fixed, documented per-request cap
      (`max_days_per_request`) - real history goes back years, but a
      single charts/intraday call 400s past 90 days (DH-905), and this
      codebase doesn't chunk around it for spot/future the way
      option_backtest.py does for options. `earliest_available_date`
      stays None - not worth a live probe for a constant.
    - Delta Exchange India (CRYPTO): no per-request day cap, but real
      history is much shallower and grows day by day - `earliest_available_date`
      is live-probed and cached (see DeltaProvider.get_data_availability).
      `max_days_per_request` stays None."""

    exchange: str
    symbol: str
    interval: str
    max_days_per_request: Optional[int] = None
    earliest_available_date: Optional[str] = None  # ISO date "YYYY-MM-DD"
    note: str


class CandleCacheStatus(BaseModel):
    """Backs GET /candles/cache-status - whether GET /candles/history's own
    in-memory cache (app/api/routes/candles.py's _history_cache) currently
    holds an entry for one exact (exchange, symbol, interval, from, to)
    tuple, and when it was fetched. `fetched_at` is None whenever `cached`
    is False (nothing to report) - never a stale leftover value."""

    cached: bool
    fetched_at: Optional[str] = None  # ISO 8601 UTC timestamp


class OrderBlock(BaseModel):
    """One supply/demand zone detected on a single candle series - part of
    GET /order-blocks' ChartStructure, backing the Live Chart's
    multi-timeframe overlays (see app/domain/order_blocks.py and
    docs/architecture.md § "Live chart - multi-timeframe order blocks").

    `role`: "orderblock" (a fresh/tested zone) or "breaker" (an order
    block price closed through, kept with polarity flipped - a broken
    demand OB becomes a supply breaker, acting as resistance on retest).
    `kind` is what the zone acts as *now* (so a breaker's kind is the
    opposite of the order block it came from). `proximal`/`distal` are the
    price edges: proximal is the one nearer to price (a demand zone's top,
    a supply zone's bottom), distal the far one. `origin_timestamp` is the
    ISO-8601 start time of the candle it formed from - its left edge on a
    chart; the right edge auto-extends. `mitigated` = price has since
    traded back to the proximal edge at least once (still valid, just
    tested)."""

    kind: Literal["demand", "supply"]
    role: Literal["orderblock", "breaker"] = "orderblock"
    proximal: float
    distal: float
    origin_timestamp: str
    mitigated: bool
    # True when the zone opposes the current market-structure trend (a
    # demand zone in a downtrend, or supply in an uptrend) - the frontend
    # dims these. False when there's no clear trend. See structure_state.
    counter_trend: bool = False


class Fvg(BaseModel):
    """A 3-candle fair value gap (imbalance) - part of GET /order-blocks'
    ChartStructure. `kind` is the direction of the displacement that
    opened it. `top`/`bottom` are the gap's price edges; `origin_timestamp`
    is the middle (displacement) candle's start - the gap's left edge, it
    extends right until filled. `filled` = a later candle's wick (or
    close) has entered the gap from the outside without yet closing clean
    through; gaps a candle has closed through are dropped, never returned."""

    kind: Literal["bullish", "bearish"]
    top: float
    bottom: float
    origin_timestamp: str
    filled: bool


class StructureEvent(BaseModel):
    """One market-structure break - part of GET /order-blocks'
    ChartStructure. `kind`: "bos" (break of structure, trend continuation)
    or "choch" (change of character, the break that flipped the trend).
    `direction` is which way the break went; `price` is the swing level
    that broke; `timestamp` is the ISO-8601 start of the candle that
    closed through it; `from_timestamp` is the start of the earlier candle
    that *formed* that swing high/low - so a chart can draw the level as a
    line spanning only from the pivot to the break, not full-width. See
    structure_state in app/domain/order_blocks.py."""

    kind: Literal["bos", "choch"]
    direction: Literal["up", "down"]
    price: float
    timestamp: str
    from_timestamp: str


class MarketRegime(BaseModel):
    """GET /regime - a coarse "is this trending or chopping right now"
    read for one (exchange, symbol, interval), for the Live Chart's regime
    badge. `regime` buckets ADX strength + the structure trend;
    `atr_percentile` is where current volatility sits in its own recent
    range (0-100); `advice` is one line of plain guidance. See
    app/domain/regime.py."""

    regime: Literal["trending_up", "trending_down", "ranging", "transitional"]
    adx: float
    atr_percentile: int
    trend: Literal["up", "down", "range"]
    advice: str


class NewsArticle(BaseModel):
    """One headline within GET /news' NewsDigest - see that model. Backed
    by plain publisher RSS feeds (ET/Mint for NSE-MCX, CoinDesk/
    Cointelegraph for crypto - see app/providers/news.py, no API key or
    quota for any of them); `relevance_score`/`why` are the AI analysis
    layered on top (that module's _analyze_via_ai) - both None when
    OPENROUTER_API_KEY isn't configured or that call failed, in which case
    this is just the raw RSS headline."""

    title: str
    url: str
    source: str
    published_at: str
    image_url: Optional[str] = None
    relevance_score: Optional[int] = None
    why: Optional[str] = None


class NewsDigest(BaseModel):
    """GET /news response - the Live Chart's News tab. `articles` is the
    RSS feed matched to the underlying by keyword (see
    app/providers/news.py's _KEYWORDS), filtered and scored by AI down to
    the ones actually relevant to its likely trend, sorted newest-
    published first (relevance drives which articles make the cut, not
    their order in this list). `bias`/`bias_reason`/`digest` are that same
    analysis' overall read. Without OPENROUTER_API_KEY configured (or on
    an AI-call failure), this degrades to bias="neutral", digest/
    bias_reason explaining why, and `articles` as the unscored, unfiltered
    RSS list. Every digest produced also gets logged to
    market_data.news_history - see GET /news/history and
    app/providers/news.py's _persist_digest."""

    bias: Literal["bullish", "bearish", "neutral"]
    bias_reason: str
    digest: str
    articles: list[NewsArticle]


class NewsHistoryPoint(BaseModel):
    """One market_data.news_history row - GET /news/history. A past
    digest, so its bias/articles can later be checked against what price
    actually did afterward - same purpose as SentimentHistoryPoint above,
    for the News tab's AI read instead of the OI-based sentiment badge."""

    model_config = ConfigDict(from_attributes=True)

    recorded_at: datetime
    bias: Literal["bullish", "bearish", "neutral"]
    bias_reason: str
    digest: str
    articles: list[NewsArticle]


class EconomicEvent(BaseModel):
    """GET /calendar - one scheduled macro event (a Fed decision, a CPI
    print, ...) for the Live Chart's Events tab. Backed by Forex Factory's
    public calendar feed (see app/providers/calendar.py) - `currency` is
    the 3-letter code the feed itself uses (a country/bloc, not a
    tradeable symbol - e.g. "USD" for a Fed release), matched to a chart
    underlying by app/providers/calendar.py's _CURRENCY_FOR_UNDERLYING
    (every underlying here maps to USD - the feed doesn't cover INR at
    all, see that module's comment). `forecast`/`previous`/`actual` are
    the feed's own free-text values (units vary by indicator - "2.5%",
    "228K", ...); `actual` is optional defensively but wasn't observed
    populated even for already-past events in this feed (confirmed live
    2026-09-12) - treat its absence as normal, not a bug."""

    title: str
    currency: str
    timestamp: str
    impact: Literal["low", "medium", "high", "holiday"]
    forecast: Optional[str] = None
    previous: Optional[str] = None
    actual: Optional[str] = None


class TrendChange(BaseModel):
    """One confirmed-trend flip - part of GET /order-blocks' ChartStructure.
    Emitted at a BOS/CHoCH break where `structure_state`'s confirmed trend
    changed value: `range` -> `up`/`down` (a new trend established out of
    neutral), `up`/`down` -> `range` (trend lost to a CHoCH), or a direct
    `up` <-> `down`. `trend` is the value it became; `timestamp` is the
    ISO-8601 start of the candle that closed through, `price` the swing
    level that broke. See structure_state in app/domain/order_blocks.py."""

    timestamp: str
    price: float
    trend: Literal["up", "down", "range"]


class Setup(BaseModel):
    """One rejection-confirmed trade setup - part of GET /order-blocks'
    ChartStructure (when `setups=true`). Only ever *with* the current
    trend (long at a demand zone in an uptrend / short at supply in a
    downtrend). `entry` is a stop at the confirmation candle's own
    extreme, `stop_loss` sits ATR-buffered beyond the zone's far edge,
    `target` is the post-impulse swing extreme. `status` walks
    confirmed -> triggered -> hit_target / hit_sl, or -> invalidated (the
    zone broke, or the stop was closed through before entry). See
    detect_setups in app/domain/order_blocks.py."""

    direction: Literal["long", "short"]
    status: Literal["confirmed", "triggered", "hit_target", "hit_sl", "invalidated"]
    entry: float
    stop_loss: float
    target: float
    risk_reward: float
    zone_proximal: float
    zone_distal: float
    confirmed_timestamp: str  # the confirmation candle - the setup's left edge on a chart
    resolved_timestamp: Optional[str] = None  # when it hit target / SL / invalidated; None while live


class ChartStructure(BaseModel):
    """GET /order-blocks - the SMC structure for one (exchange, symbol,
    interval): order blocks (+ breakers), fair value gaps, the running
    up/down/range trend, the recent BOS/CHoCH breaks, the points at which
    that trend flipped value (`trend_changes`), and (when `setups=true`)
    rejection-confirmed trade setups. See app/domain/order_blocks.py."""

    order_blocks: list[OrderBlock]
    fvgs: list[Fvg]
    trend: Literal["up", "down", "range"] = "range"
    events: list[StructureEvent] = []
    trend_changes: list[TrendChange] = []
    setups: list[Setup] = []


class OptionGreeks(BaseModel):
    """Dhan's option-chain response doesn't include rho - only the first
    four. Delta Exchange's does (Phase 2 of the crypto module, see
    docs/architecture.md) - rho stays unset (None) for Dhan-sourced legs."""

    delta: float
    theta: float
    gamma: float
    vega: float
    rho: Optional[float] = None


class OptionLegQuote(BaseModel):
    """One CE or PE leg at one strike - see DhanProvider.get_option_chain
    and DeltaProvider.get_option_chain (Phase 2 of the crypto module).
    Trimmed from Dhan's raw response to what strike/strategy selection
    (Phase 4b) actually needs; average_price/previous_close_price/
    previous_volume/bid-ask *quantity* are dropped, easy to add back if a
    later phase needs them. previous_oi is Optional (Dhan always sends
    it; Delta's ticker response has no previous-OI figure at all, only a
    dollar-denominated 6h change, not a contract-count delta) and volume
    is float (Dhan's is a whole share/contract count; Delta's is
    asset-denominated, e.g. 0.04 BTC) - both widenings, backward
    compatible with Dhan's existing construction."""

    security_id: str
    last_price: float
    oi: int
    previous_oi: Optional[int] = None
    # The option's own close the day before (Dhan always sends it; Delta has none): what makes the premium change measurable.
    previous_close_price: Optional[float] = None
    volume: float
    implied_volatility: float
    top_bid_price: float
    top_ask_price: float
    greeks: OptionGreeks
    # Computed by app/domain/moneyness.py at fetch time - not something
    # either provider's response itself carries.
    moneyness: Literal["ITM", "ATM", "OTM"]


class OptionChainStrike(BaseModel):
    strike: float
    ce: Optional[OptionLegQuote] = None
    pe: Optional[OptionLegQuote] = None


class OptionChain(BaseModel):
    """GET /options/chain - see DhanProvider.get_option_chain."""

    underlying_symbol: str
    underlying_exchange: str
    expiry: str
    underlying_last_price: float
    strikes: list[OptionChainStrike]  # sorted ascending by strike


class OptionOiLeg(BaseModel):
    """One CE or PE leg's OI-analysis figures at one strike, for GET
    /options/oi-summary - a lighter, analysis-focused sibling of
    OptionLegQuote above (Phase 4b's leg-selection chain) rather than a
    mutation of it, so this feature can evolve independently of what
    execution/signal-processing's own option_templates.py mirrors already
    depend on. oi_change_5m/15m are None until DhanProvider's in-memory OI
    history buffer (see its own comment) has a sample old enough to diff
    against - typically the first ~5/15 minutes after this backend last
    restarted, or for a strike nobody has fetched before."""

    oi: int
    oi_change_5m: Optional[int] = None
    oi_change_15m: Optional[int] = None
    implied_volatility: float
    last_price: float
    volume: float
    top_bid_price: float
    top_ask_price: float
    moneyness: Literal["ITM", "ATM", "OTM"]
    # Premium change over the same 15m window oi_change_15m uses - None
    # under the same "no old-enough sample yet" condition. Paired with
    # oi_change_15m to derive `buildup` below; not shown as its own
    # column, just the input to that classification.
    price_change_15m: Optional[float] = None
    # Classic OI-vs-price buildup read (price up/down x OI up/down) -
    # None whenever either input change is None or exactly zero (nothing
    # to classify yet, or between two flat samples). See
    # app/domain/oi_summary.py's _classify_buildup for the mapping.
    buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None


class OptionOiSummaryStrike(BaseModel):
    strike: float
    call: Optional[OptionOiLeg] = None
    put: Optional[OptionOiLeg] = None


class OptionOiSummary(BaseModel):
    """GET /options/oi-summary - PCR + aggregate OI-change + per-strike
    breakdown for one (exchange, symbol, expiry), built (app/domain/
    oi_summary.py's build_oi_summary) from the same DhanProvider.
    get_option_chain fetch GET /options/chain uses, plus its in-memory OI
    history buffer. signal-generation's OI Summary page is the only
    consumer - not used anywhere in the resolve/order-placement path."""

    underlying_symbol: str
    underlying_exchange: str
    expiry: str
    underlying_last_price: float
    total_call_oi: int
    total_put_oi: int
    # total_put_oi / total_call_oi - the standard OI-based Put/Call
    # Ratio. None only if total_call_oi is 0 (division undefined).
    pcr: Optional[float] = None
    # Summed leg-level changes across the whole chain - None (not 0) if
    # NOT EVERY leg in the sum has a change figure yet, so a partially
    # warmed-up buffer doesn't silently understate the true total.
    total_call_oi_change_5m: Optional[int] = None
    total_put_oi_change_5m: Optional[int] = None
    total_call_oi_change_15m: Optional[int] = None
    total_put_oi_change_15m: Optional[int] = None
    # Chain-wide buildup classification for the TOTAL figures above,
    # against the underlying's own spot-price direction rather than any
    # one leg's premium (see app/domain/oi_summary.py's build_oi_summary
    # for the reasoning - OptionOiLeg.buildup below is the per-leg,
    # premium-based equivalent this is deliberately NOT reusing for a
    # chain-wide sum). Uses the 5m window (not 15m, unlike the per-leg
    # buildup) - this is shown next to total_call/put_oi_change_5m above,
    # not the 15m figures, and classifying from a different window than
    # the number it sits beside made the two look like they disagreed.
    # None until the spot-price history has warmed up.
    total_call_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    total_put_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    atm_call_iv: Optional[float] = None
    atm_put_iv: Optional[float] = None
    strikes: list[OptionOiSummaryStrike]  # sorted ascending by strike


class OptionLegCandle(BaseModel):
    """GET /options/leg-history - one completed bar of a single option
    leg's historical premium, tracked *relative to spot* (e.g. always the
    ATM strike, or always 2 strikes OTM) rather than a fixed strike price -
    see DhanProvider.get_option_leg_history. Phase 4c (backtesting) only;
    unrelated to OptionChainStrike/OptionLegQuote above (Phase 4a's live
    chain snapshot, keyed by an actual strike price, not a rolling
    strike-offset label)."""

    symbol: str
    option_type: str  # "CE" | "PE"
    strike: str  # e.g. "ATM", "ATM+2", "ATM-2" - Dhan resolves the real strike server-side per bar
    expiry_flag: str  # "WEEK" | "MONTH"
    expiry_code: int
    interval: str
    timestamp: str  # ISO-8601, the bar's start time
    open: float
    high: float
    low: float
    close: float


class ResolvedUnderlying(BaseModel):
    """What GET /instruments/resolve returns for a logical underlying
    (e.g. "GOLDM", "NIFTY") - see DhanProvider.resolve_underlying.
    chart_symbol/chart_exchange: what to fetch candles for and compute
    indicators on. trade_symbol/trade_exchange: what an actual signal
    should be opened on - equal to the chart fields for instruments with
    no continuous spot (commodity futures), different for ones with both
    a spot and a tradeable derivative (indices)."""

    chart_symbol: str
    chart_exchange: str
    trade_symbol: str
    trade_exchange: str
    lot_size: float  # int for NSE/MCX F&O; a real fraction for Delta CRYPTO perpetuals (e.g. BTCUSD=0.001)
    expiry: Optional[str] = None  # ISO date - the trade contract's expiry


SentimentDirection = Literal["bullish", "bearish", "neutral"]
SentimentStrength = Literal["mild", "strong", "very_strong"]


class UnderlyingSentiment(BaseModel):
    """One watchlist underlying's OI-based directional read - see
    app/domain/sentiment.py. score_5m/15m are a percent-of-total-OI put-
    minus-call OI shift; None (with `error` set) if this underlying's
    option chain couldn't be fetched this round (e.g. a Dhan 401/429) -
    GET /options/sentiment degrades that one underlying rather than
    failing the whole response."""

    symbol: str
    score_5m: Optional[float] = None
    score_15m: Optional[float] = None
    direction: SentimentDirection
    strength: Optional[SentimentStrength] = None
    # The ATM strike's own call/put buildup classification (see
    # app/domain/sentiment.py's _atm_buildups) - that leg's own OI change
    # vs its own PREMIUM change, the same per-leg read OptionOiLeg.buildup
    # already carries on the OI-by-strike table. Deliberately two separate
    # values, not merged into one label - a rising call OI and a rising
    # put OI mean different things, same reason score_5m/15m itself is a
    # put-minus-call SKEW rather than a summed figure.
    atm_call_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    atm_put_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    error: Optional[str] = None


class ExchangeSentiment(BaseModel):
    """NSE or MCX's combined sentiment - the mean of its watchlist
    underlyings' scores (see app/domain/sentiment.py's SENTIMENT_UNDERLYINGS),
    not a literal scan of the whole exchange's option universe."""

    direction: SentimentDirection
    strength: Optional[SentimentStrength] = None
    score: Optional[float] = None
    underlyings: list[UnderlyingSentiment]


class MarketSentiment(BaseModel):
    """GET /options/sentiment - backs the shell header's sentiment badges."""

    exchanges: dict[str, ExchangeSentiment]


class PlaceOrderRequest(BaseModel):
    """POST /dhan/orders body - live-broker-adapter P0 (see
    docs/architecture.md). `symbol` is this service's own plain symbol
    (resolved to a Dhan security ID/segment server-side via
    resolve_feed_target, see DhanProvider.place_order), not a Dhan ID -
    execution never needs to know those. `correlation_id` should carry
    execution's own broker_orders.client_order_id, for the submit-then-
    crash idempotency story - see DhanProvider.place_order's own docstring
    on why that dedup isn't yet confirmed to actually work Dhan-side."""

    symbol: str
    exchange: str
    transaction_type: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0)
    order_type: Literal["MARKET", "LIMIT", "STOP_LOSS", "STOP_LOSS_MARKET"]
    product_type: Literal["CNC", "INTRADAY", "MARGIN", "MTF"]
    price: Optional[float] = None
    trigger_price: Optional[float] = None
    correlation_id: Optional[str] = None


class InternalPlaceOrderRequest(PlaceOrderRequest):
    """service-to-service counterpart to PlaceOrderRequest - live-broker-
    adapter P2 (see docs/architecture.md), for execution's scheduler jobs
    (real square-off, reactive live exits), which have no live user bearer
    token to forward. `user_id` stands in for require_user_id's decoded
    JWT claim - see GET /internal/dhan/order-book's own docstring for the
    same shared-secret-instead-of-JWT reasoning."""

    user_id: UUID


class ModifyOrderRequest(BaseModel):
    """PUT /dhan/orders/{order_id} body - only what the trailing-SL
    reconciliation job (execution) actually needs to change on a resting
    order, see DhanProvider.modify_order's own docstring."""

    order_type: Literal["MARKET", "LIMIT", "STOP_LOSS", "STOP_LOSS_MARKET"]
    quantity: int = Field(gt=0)
    price: Optional[float] = None
    trigger_price: Optional[float] = None


class InternalModifyOrderRequest(ModifyOrderRequest):
    """service-to-service counterpart to ModifyOrderRequest - see
    InternalPlaceOrderRequest's own docstring. Needs `exchange` too (unlike
    the user-token route, which takes it as a query param) since this
    isn't nested under a path that already carries it."""

    user_id: UUID
    exchange: str


class OrderResponse(BaseModel):
    """Deliberately a thin, permissive passthrough of Dhan's own raw
    response rather than a strict field-by-field mirror - see
    DhanProvider.place_order's own docstring on why the exact response
    shape isn't yet confirmed live. execution's caller is expected to
    read `raw` for whatever Dhan actually sent back (order id, status,
    etc.) rather than this service guessing at a stable contract for
    something that hasn't been exercised against the real API yet."""

    raw: dict


class OrderBookResponse(BaseModel):
    orders: list[dict]


class FundsResponse(BaseModel):
    raw: dict


class ComboMarginLeg(BaseModel):
    """One leg of a POST /dhan/margin/combo request - shaped like
    DhanProvider.get_margin's own params. `security_id`/`exchange_segment`
    are Dhan's own values (e.g. an option chain leg's own security_id, and
    "NSE_FNO" for an option/future), not resolved from a bare symbol here -
    the caller (weekly_advisor) already has these from the same option-
    chain fetch it used to pick the strikes. See DhanProvider.get_margin's
    own docstring for the quantity/lot-size requirement - a wrong quantity
    here fails with the same generic Dhan error as a genuinely malformed
    request."""

    security_id: str
    exchange_segment: str
    transaction_type: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0)
    product_type: str
    price: float
    trigger_price: Optional[float] = None


class ComboMarginRequest(BaseModel):
    legs: list[ComboMarginLeg] = Field(min_length=1)


class MarginResponse(BaseModel):
    """Deliberately a thin, permissive passthrough of Dhan's own raw
    response rather than a strict field-by-field mirror - the single-order
    and multi-leg/combo endpoints return DIFFERENT shapes (confirmed live
    2026-09-22, see DhanProvider.get_margin/get_combo_margin's own
    docstrings), so one strict model wouldn't fit both anyway. Caller
    reads `raw` for whatever Dhan actually sent back."""

    raw: dict


class DhanOrderUpdatePostback(BaseModel):
    """POST /dhan/order-update/{secret} body - Dhan's own postback shape
    isn't documented/confirmed live yet (see config.py's own comment on
    the secret-path-segment protection this route relies on instead of a
    signature check), so this is deliberately permissive: every field
    Optional, extra fields ignored rather than 422ing a payload Dhan
    actually sent just because this mirror is incomplete. Relayed
    as-is (see the route) to execution's own internal ingestion endpoint,
    which is what actually interprets/validates it against broker_orders -
    market-data holds no order state of its own to validate against."""

    model_config = ConfigDict(extra="allow")

    orderId: Optional[str] = None
    orderStatus: Optional[str] = None
    correlationId: Optional[str] = None


class SentimentHistoryPoint(BaseModel):
    """One market_data.sentiment_history row - GET /options/sentiment-history.
    spot_price is the underlying's own price at that same recorded_at (not
    converted/adjusted), so it can be plotted directly against direction/
    strength to check whether price actually moved the way the OI read
    predicted."""

    model_config = ConfigDict(from_attributes=True)

    recorded_at: datetime
    direction: SentimentDirection
    strength: Optional[SentimentStrength] = None
    score_5m: Optional[float] = None
    score_15m: Optional[float] = None
    spot_price: Optional[float] = None
    # See UnderlyingSentiment's own comment - the ATM strike's own
    # call/put buildup classification at this snapshot, deliberately kept
    # as two separate values.
    atm_call_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    atm_put_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    error: Optional[str] = None


class SentimentHistoryDay(BaseModel):
    """GET /options/sentiment-history's full response - one calendar day's
    points, PLUS that same day's session_start/session_end already resolved
    from app.domain.sentiment.SEGMENT_SESSION_HOURS (see session_bounds) -
    so SentimentHistoryChart.tsx doesn't need its own copy of session-hours
    logic to bound its x-axis. One definition, in this backend, shared by
    both the scheduled recorder (is_within_session) and this read path."""

    exchange: str
    session_start: datetime
    session_end: datetime
    points: list[SentimentHistoryPoint]


class PriceAlertCreate(BaseModel):
    """POST /price-alerts - a standalone price level to watch. `direction`
    'above'/'below' fire once the LTP is on that side of `target_price`;
    'cross' fires on either crossing. `repeat` re-arms after firing (else
    one-shot). See app/domain/price_alerts.py."""

    exchange: str = Field(min_length=1, max_length=16)
    symbol: str = Field(min_length=1, max_length=40)
    target_price: float = Field(gt=0)
    direction: Literal["above", "below", "cross"]
    note: Optional[str] = Field(default=None, max_length=280)
    repeat: bool = False


class PriceAlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    exchange: str
    symbol: str
    target_price: float
    direction: Literal["above", "below", "cross"]
    note: Optional[str] = None
    repeat: bool
    active: bool
    last_side: Optional[str] = None
    created_at: datetime
    last_triggered_at: Optional[datetime] = None
    trigger_count: int
    # Crossings that could not be delivered (no chat set, Telegram down...), and why. A one-shot alert stays armed while this is > 0.
    delivery_failures: int = 0
    last_error: Optional[str] = None
    # The price when the alert was created, so the page can say how far away the level is. Only set on the create response.
    current_price: Optional[float] = None


class CustomScreenCreate(BaseModel):
    """POST/PUT for a saved custom equity screen - see app/domain/
    screener_expr.py for the expression grammar. Not validated for actually
    PARSING here (a Field regex can't check that) - the route parses it
    itself and returns a 422 with the parser's own plain-language reason on
    anything that does not. is_fno/index_membership/min_price/max_price
    omitted (None) each mean "no filter on that dimension"."""

    label: str = Field(min_length=1, max_length=80)
    expression: str = Field(min_length=1, max_length=500)
    is_fno: Optional[bool] = None
    index_membership: Optional[str] = Field(default=None, max_length=40)
    min_price: Optional[float] = Field(default=None, gt=0)
    max_price: Optional[float] = Field(default=None, gt=0)


class CustomScreenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    expression: str
    is_fno: Optional[bool] = None
    index_membership: Optional[str] = None
    min_price: Optional[float] = None
    max_price: Optional[float] = None
    created_at: datetime
    updated_at: datetime


class CustomScreenMatchOut(BaseModel):
    symbol: str
    exchange: str
    close: float


class CustomScreenRunResult(BaseModel):
    """GET /custom-screens/{id}/run and POST /custom-screens/preview both
    return this - snapshot_date is the EOD date the universe/close prices
    were read as of (None if equity_screener_snapshot has no rows yet -
    the EOD job hasn't run), candidates is how many stocks passed the
    base-universe filters before the expression was evaluated against
    them (for "3 of 214 F&O stocks matched" type framing), matches is
    who actually matched the expression."""

    snapshot_date: Optional[date] = None
    candidates: int
    matches: list[CustomScreenMatchOut]
    # Only for an expression that reads intraday bars (m15_close ...): how many candidates were left out because their intraday data
    # could not be fetched (the per-run limit, or the feed refused), and why, in a sentence to show. 0 / None otherwise.
    intraday_skipped: int = 0
    intraday_note: Optional[str] = None


class OiEodSnapshotHistoryPoint(BaseModel):
    """One earlier day's totals for the sparkline on GET /oi-buildup - a
    trimmed view of market_data.oi_eod_snapshot (no PCR/buildup/changes,
    just enough to plot a trend line)."""

    model_config = ConfigDict(from_attributes=True)

    snapshot_date: date
    total_call_oi: int
    total_put_oi: int
    spot_price: Optional[float] = None
    call_activity: Optional[str] = None
    put_activity: Optional[str] = None


class OiEodSnapshotOut(BaseModel):
    """One NSE F&O stock's most recent EOD OI snapshot, for GET
    /oi-buildup's all-stocks screener - see app/domain/oi_buildup.py and
    app/scheduler.py's _record_oi_eod_snapshot (the job that writes
    market_data.oi_eod_snapshot, once per trading day, after close).

    call_oi_change_pct/put_oi_change_pct/price_change_pct and
    call_buildup/put_buildup are all day-over-day (this snapshot vs. the
    PREVIOUS trading day's own row for this symbol) - None on a symbol's
    very first snapshot day, since there's nothing yet to diff against.
    Two separate buildup badges, not one merged verdict - same "a rising
    call OI and a rising put OI mean different things" reasoning as
    app/domain/sentiment.py's _atm_buildups and build_oi_summary's own
    chain-wide total_call_buildup/total_put_buildup.

    history is oldest-first, capped to whatever the request asked for
    (see get_oi_buildup's own `history_days` param) - the sparkline's data
    series, INCLUDING this row's own date as its last point so the line
    doesn't visually stop one day short."""

    model_config = ConfigDict(from_attributes=True)

    symbol: str
    exchange: str
    snapshot_date: date
    spot_price: Optional[float] = None
    total_call_oi: int
    total_put_oi: int
    pcr: Optional[float] = None
    call_oi_change_pct: Optional[float] = None
    put_oi_change_pct: Optional[float] = None
    price_change_pct: Optional[float] = None
    call_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    put_buildup: Optional[Literal["long_buildup", "short_buildup", "short_covering", "long_unwinding"]] = None
    # Measured from the option's own premium, from the day it was first recorded on; None before that (the buildups above are the underlying-price proxy).
    call_premium_change_pct: Optional[float] = None
    put_premium_change_pct: Optional[float] = None
    call_activity: Optional[Literal["buying", "writing", "writers_covering", "unwinding"]] = None
    put_activity: Optional[Literal["buying", "writing", "writers_covering", "unwinding"]] = None
    history: list[OiEodSnapshotHistoryPoint] = Field(default_factory=list)


class OiBuildupScreenerOut(BaseModel):
    """GET /oi-buildup's full response - every NSE F&O stock's latest EOD
    snapshot, plus which trading day that is (all rows share the same
    snapshot_date - the most recent date app/scheduler.py's
    _record_oi_eod_snapshot successfully ran for)."""

    snapshot_date: date
    rows: list[OiEodSnapshotOut]


class EquityScreenerHistoryPoint(BaseModel):
    """One earlier day's close for the sparkline on GET /equity-screener -
    a trimmed view of market_data.equity_screener_snapshot, same shape as
    OiEodSnapshotHistoryPoint above."""

    model_config = ConfigDict(from_attributes=True)

    snapshot_date: date
    close: float


class EquityScreenerRowOut(BaseModel):
    """One NSE equity's most recent EOD momentum/trend + 52-week-proximity
    read, for GET /equity-screener's all-equities screener - see
    app/domain/equity_screener.py and app/scheduler.py's
    _record_equity_screener_snapshot (the job that writes
    market_data.equity_screener_snapshot, once per trading day). Unlike
    OiEodSnapshotOut, every field here is recomputed fresh each day from
    a trailing window of real Dhan daily bars, not diffed against
    yesterday's own row - so nothing here is ever None just because
    "there's no previous day yet" (only high_52w/low_52w/pct_from_52w_*/
    proximity can be None, and only for a symbol with under
    MIN_BARS_FOR_52W_PROXIMITY days of real trading history)."""

    model_config = ConfigDict(from_attributes=True)

    symbol: str
    exchange: str
    snapshot_date: date
    close: float
    pct_change_5d: Optional[float] = None
    pct_change_20d: Optional[float] = None
    adx: Optional[float] = None
    regime: Optional[Literal["trending_up", "trending_down", "ranging", "transitional"]] = None
    high_52w: Optional[float] = None
    low_52w: Optional[float] = None
    pct_from_52w_high: Optional[float] = None
    pct_from_52w_low: Optional[float] = None
    proximity: Optional[Literal["near_52w_high", "near_52w_low"]] = None
    is_fno: bool = False
    # The index keys the stock belongs to (NIFTY500, NIFTYMIDCAP150, ...); empty for a stock in none of the synced indices (mostly illiquid micro-caps).
    universes: list[str] = Field(default_factory=list)
    avg_turnover_cr: Optional[float] = None
    ret_3m_pct: Optional[float] = None
    mom_12_1_pct: Optional[float] = None
    rsi3: Optional[float] = None
    dist_ema20_pct: Optional[float] = None
    atr_pct: Optional[float] = None
    vol_ratio: Optional[float] = None
    # 0-100 rank (100 = strongest) of the 3-month return and of the 12-1 momentum score among the stocks trading at least Rs 5 Cr a day; None for the rest.
    rs_3m_pctile: Optional[float] = None
    rs_12m_pctile: Optional[float] = None
    history: list[EquityScreenerHistoryPoint] = Field(default_factory=list)


class EquityScreenerOut(BaseModel):
    """GET /equity-screener's full response - every NSE equity's latest
    EOD read, plus which trading day that is."""

    snapshot_date: date
    rows: list[EquityScreenerRowOut]


class JobRunOut(BaseModel):
    """One run of a background job, for GET /jobs."""

    id: str
    status: Literal["running", "succeeded", "partial", "failed", "skipped", "interrupted"]
    started_at: datetime
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None  # for a running one, how long it has been going
    total: Optional[int] = None
    done: int = 0
    tally: dict[str, int] = {}
    message: Optional[str] = None


class JobOut(BaseModel):
    job_id: str
    label: str
    what: str
    schedule: str
    next_run_at: Optional[datetime] = None
    running: Optional[JobRunOut] = None
    last_run: Optional[JobRunOut] = None  # the latest run that has ended, however it ended
    last_success: Optional[JobRunOut] = None  # the latest run that ended 'succeeded'
    recent: list[JobRunOut] = []  # newest first, including one still running
    can_run_now: bool = False  # an admin may start it by hand (POST /jobs/{id}/run)


class JobsOut(BaseModel):
    jobs: list[JobOut]


class PremarketInputOut(BaseModel):
    key: str
    label: str
    group: str
    ok: bool
    value: Optional[float] = None
    change: Optional[float] = None  # % for prices, basis points for the yields (see `unit`)
    unit: Literal["pct", "bp", "pt"] = "pct"
    source: str = ""
    error: Optional[str] = None


class PremarketFactorOut(BaseModel):
    key: str
    label: str
    move: Optional[float] = None
    score: Optional[float] = None
    weight: float


class PremarketRulesOut(BaseModel):
    score: float
    bias: Literal["bullish", "bearish", "neutral"]
    coverage: float
    gift_gap_pct: Optional[float] = None
    factors: list[PremarketFactorOut]


class PremarketAiOut(BaseModel):
    bias: Literal["bullish", "bearish", "neutral"]
    confidence: int
    one_liner: str
    reasons: list[str]
    risks: list[str]
    watch: str
    macro_context: Optional[str] = None  # how the domestic backdrop frames bond yields and sentiment (absent on older reports)


class PremarketIndicatorOut(BaseModel):
    key: str
    label: str
    unit: Literal["pct", "usd_bn"]
    ok: bool
    value: Optional[float] = None
    previous: Optional[float] = None
    change: Optional[float] = None
    period: Optional[date] = None  # the last day of the period the print covers
    error: Optional[str] = None


class PremarketRbiSummaryOut(BaseModel):
    """An AI summary of the item's FULL text (read once). `stance` is hawkish/dovish/neutral only when the text itself signals
    a policy direction, else "not about policy"."""

    text: str
    stance: Literal["hawkish", "dovish", "neutral", "not about policy"]
    rates: Optional[str] = None  # what the text explicitly says about rates, inflation or liquidity
    model: Optional[str] = None


class PremarketRbiItemOut(BaseModel):
    title: str
    url: Optional[str] = None
    published: Optional[datetime] = None
    kind: Literal["press release", "speech"]
    summary: Optional[PremarketRbiSummaryOut] = None


class PremarketMacroDerivedOut(BaseModel):
    real_rate: Optional[float] = None  # repo rate minus CPI inflation, in percentage points
    spread_10y_repo: Optional[float] = None  # India 10Y yield minus the repo rate, in percentage points
    india_10y: Optional[float] = None


class PremarketMacroOut(BaseModel):
    indicators: list[PremarketIndicatorOut]
    derived: PremarketMacroDerivedOut
    rbi: list[PremarketRbiItemOut]


class PremarketReportOut(BaseModel):
    """GET /premarket - the day's overnight inputs, the rule-based score, and the model's own call on them. `bias` is
    the model's when it ran, else the rules'; `agree` says whether the two match (None when the model did not run)."""

    day: date
    generated_at: datetime
    bias: Literal["bullish", "bearish", "neutral"]
    agree: Optional[bool] = None
    model: Optional[str] = None
    ai_error: Optional[str] = None
    inputs: list[PremarketInputOut]
    rules: PremarketRulesOut
    ai: Optional[PremarketAiOut] = None
    macro: Optional[PremarketMacroOut] = None
    # MCX/crypto briefs only: the rules-based read is shown at once and the model's read is still being prepared.
    ai_pending: bool = False
    # When the AI read was actually made, and whether this build reused it because the numbers had not meaningfully changed.
    ai_read_at: Optional[datetime] = None
    ai_reused: bool = False
    # While ai_pending: when the model was asked and which model it is, so the page can show the read in progress.
    ai_requested_at: Optional[datetime] = None
    # The AI read was not asked for on load (AI_ON_LOAD is off): the rule-based read is shown, and Refresh runs the model.
    ai_deferred: bool = False
    ai_model: Optional[str] = None
