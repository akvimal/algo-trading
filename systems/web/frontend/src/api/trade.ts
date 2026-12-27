import { api } from "./http";
import { uploadTradeSnapshot } from "./tradeSnapshots";
import type { AiRead, Candle, Ltp, MarketRegime, OiSummary, OptionChain, OptionGroup, OptionLegPreview, PendingOrder, Position, ResolvedUnderlying, Segment, SentimentHistoryDay } from "./types";
import type { OrderRequest } from "../pages/tradeModel";
import type { OpenLevel } from "../chart/trades";
import { groupsApi, positionsApi } from "./rupees";

export const resolveUnderlying = (segment: Segment, symbol: string) =>
  api<ResolvedUnderlying>("marketData", `/instruments/resolve?segment=${segment}&underlying=${encodeURIComponent(symbol)}`);

/** Any OPEN spot/future position or option group already on this (segment, symbol) - backs the
 * Scan page's inline trade panel showing an existing position's own status (with a square-off)
 * instead of, or alongside, a blank ticket. Small limit: pyramiding (Strategy.duplicate_signal_
 * policy='add_position', or any manual order - manual orders always allow it) can leave more than
 * one open, but never many. */
export const getOpenPositionsFor = (exchange: Segment, symbol: string) =>
  positionsApi(`/positions?segment=${exchange}&symbol=${encodeURIComponent(symbol)}&status=OPEN&with_live_pnl=true&limit=10`);
export const getOpenOptionGroupsFor = (exchange: Segment, symbol: string) =>
  groupsApi(`/option-groups?segment=${exchange}&symbol=${encodeURIComponent(symbol)}&status=OPEN&with_live_pnl=true&limit=10`);

const isoDay = (d: Date) => d.toISOString().slice(0, 10);

/** Recent candles for one series. `days` reaches back far enough to cover a weekend or holiday. */
export function getCandles(exchange: string, symbol: string, interval: string, days: number, now: Date = new Date(), source?: string) {
  const from = isoDay(new Date(now.getTime() - days * 86_400_000));
  const src = source ? `&source=${source}` : "";
  return api<Candle[]>("marketData", `/candles/history?exchange=${exchange}&symbol=${encodeURIComponent(symbol)}&interval=${interval}&from=${from}${src}`);
}

export const getLtp = (exchange: string, symbol: string) => api<Ltp>("marketData", `/quotes/ltp?exchange=${exchange}&symbol=${encodeURIComponent(symbol)}`);

/** The model read can take several seconds, so it is only ever fetched on a click, never polled. */
export const getAiRead = (exchange: string, symbol: string, expiry?: string) =>
  api<AiRead>("marketData", `/ai-read?exchange=${exchange}&symbol=${encodeURIComponent(symbol)}&interval=5min${expiry ? `&expiry=${encodeURIComponent(expiry)}` : ""}`);

export const getRegime = (exchange: string, symbol: string, interval: string) =>
  api<MarketRegime>("marketData", `/regime?exchange=${exchange}&symbol=${encodeURIComponent(symbol)}&interval=${interval}`);

/** The person's open trades (with live results) and their most recent closed ones, for the segments on
 * screen, to draw on the chart. Each of the four requests stands alone: a slow quote for the live result
 * must not take the closed trades away. */
export async function loadChartTrades(segments: Segment[]): Promise<{ positions: Position[]; groups: OptionGroup[] }> {
  const none = <T,>() => [] as T[];
  const calls = segments.flatMap((s) => [
    // A failed OPEN read falls back to the last good list, not to "no open trades" (that blanked the ticket's open-position card for a poll).
    positionsApi(`/positions?segment=${s}&status=OPEN&with_live_pnl=true&limit=100`).then((r) => (lastOpen.set(`p:${s}`, r), r), () => (lastOpen.get(`p:${s}`) ?? []) as Position[]),
    positionsApi(`/positions?segment=${s}&status=CLOSED&limit=50`).catch(none<Position>),
    groupsApi(`/option-groups?segment=${s}&status=OPEN&with_live_pnl=true&limit=100`).then((r) => (lastOpen.set(`g:${s}`, r), r), () => (lastOpen.get(`g:${s}`) ?? []) as OptionGroup[]),
    groupsApi(`/option-groups?segment=${s}&status=CLOSED&limit=50`).catch(none<OptionGroup>),
  ]);
  const results = await Promise.all(calls);
  return {
    positions: results.filter((_, i) => i % 4 < 2).flat().map(keepLive) as Position[],
    groups: results.filter((_, i) => i % 4 >= 2).flat().map(keepLive) as OptionGroup[],
  };
}

// A poll whose live quote failed comes back OK but with every live figure null, which blanked the open trade's P&L ("–") until the next good poll.
// Remember the last real live figures per trade (and per leg) and fill the nulls from them.
const lastLive = new Map<string, Record<string, unknown>>();
const lastOpen = new Map<string, unknown[]>();
/** Forget the remembered live figures (tests; also a sign-out should not leak one user's trades to the next). */
export function resetTradeCache() {
  lastLive.clear();
  lastOpen.clear();
}
function carry<T extends object>(key: string, row: T): T {
  const out = { ...row } as Record<string, unknown>;
  const prev = lastLive.get(key) ?? {};
  for (const [k, v] of Object.entries(out)) {
    if (!/^(live_|unrealized_pnl)/.test(k)) continue;
    if (v == null) {
      if (prev[k] != null) out[k] = prev[k];
    } else prev[k] = v;
  }
  lastLive.set(key, prev);
  return out as T;
}
function keepLive<T extends { id: string; status?: string; legs?: Array<{ id?: string }> }>(row: T): T {
  if (row.status !== "OPEN") return row;
  const out = carry(`r:${row.id}`, row);
  if (Array.isArray(row.legs)) out.legs = row.legs.map((l, i) => carry(`l:${row.id}:${l.id ?? i}`, l));
  return out;
}

/** The option-chain expiries for an underlying, nearest first. The provider can be slow to answer. */
export const getExpiries = (exchange: string, symbol: string) =>
  api<{ expiries: string[] }>("marketData", `/options/expiries?exchange=${exchange}&symbol=${encodeURIComponent(symbol)}`).then((r) => r.expiries);

/** The real option chain for one expiry - every strike's live CE/PE quote (security_id,
 * last_price, oi, moneyness). Fetched once per (exchange, symbol, expiry) so the Scan page's leg
 * table can let a person pick any strike directly and re-render instantly on every click, instead
 * of a fresh preview-legs round trip per interaction. */
export const getOptionChain = (exchange: string, symbol: string, expiry: string) =>
  api<OptionChain>("marketData", `/options/chain?exchange=${exchange}&symbol=${encodeURIComponent(symbol)}&expiry=${encodeURIComponent(expiry)}`);

export const getOiSummary = (exchange: string, symbol: string, expiry: string) =>
  api<OiSummary>("marketData", `/options/oi-summary?exchange=${exchange}&symbol=${encodeURIComponent(symbol)}&expiry=${encodeURIComponent(expiry)}`);

/** The real, current lot size for one specific option contract (its own security_id) - NOT the
 * same thing as the underlying's own lot-size concept (which returns 1 for a bare stock symbol).
 * Needed to size a Dhan margin-calculator request correctly: quantity there must be an exact
 * multiple of this, not just any number of "lots". */
export const getLotSizeForSecurity = (securityId: string, exchange: string) =>
  api<{ lot_size: number }>("marketData", `/dhan/lot-size?security_id=${encodeURIComponent(securityId)}&exchange=${exchange}`).then((r) => r.lot_size);

export type OrderCharges = { brokerage: number; tax: number; exchange: number; sebi: number; stamp: number; gst: number; dp: number; total: number };
/** What an order not yet placed would cost to get into and out of (NSE and MCX stocks and futures). */
export const getOrderCharges = (q: { segment: string; instrument_type: "spot" | "future" | "option"; horizon: "intraday" | "positional"; side: "BUY" | "SELL"; price: number; quantity: number }) =>
  api<OrderCharges>("execution", `/order-charges?${new URLSearchParams(Object.entries(q).map(([k, v]) => [k, String(v)]))}`);

/** Dhan's margin for one NSE stock or futures order (read-only). */
export const getOrderMargin = (q: { symbol: string; action: "BUY" | "SELL"; quantity: number; price: number; carry: boolean }) =>
  api<{ raw: { totalMargin?: number } }>("marketData", `/dhan/margin/order?${new URLSearchParams(Object.entries(q).map(([k, v]) => [k, String(v)]))}`);

export type ComboMarginLeg = { security_id: string; action: "BUY" | "SELL"; price: number; quantity: number };
/** Real Dhan margin for a set of legs (read-only "what if" - nothing is placed). NSE_FNO/
 * INTRADAY are hardcoded: the Scan page's OI-buildup panel is NSE stocks only, and every option
 * order it places is intraday (squared off same day, see execution's OptionPositionGroup.horizon)
 * - "MARGIN" (Dhan's held-to-expiry product) would return a different, larger figure, the wrong
 * one for what these paper positions actually are. */
export const getComboMargin = (exchange: string, legs: ComboMarginLeg[], carry = false) =>
  api<{ raw: Record<string, unknown> }>("marketData", `/dhan/margin/combo?exchange=${exchange}`, {
    method: "POST",
    json: {
      legs: legs.map((l) => ({
        security_id: l.security_id,
        exchange_segment: "NSE_FNO",
        transaction_type: l.action,
        quantity: l.quantity,
        product_type: carry ? "MARGIN" : "INTRADAY",
        price: l.price,
      })),
    },
  });

/** The legs a real order with these exact params would use, without placing anything - backs the
 * Scan page's bias-driven option panel (Bullish/Bearish -> the real recommended strikes, before
 * committing to an order). `action`: "BUY" for bullish, "SELL" for bearish - the same field a real
 * order carries, see execution's option_position_manager.preview_option_legs. `spreadWidth`
 * overrides the short/protection leg's own distance (in strikes) from the primary leg - omit for
 * the backend's own default. */
export const getOptionLegPreview = (exchange: string, symbol: string, action: "BUY" | "SELL", style: "naked" | "spread" | "credit_spread", moneyness: string, spreadWidth?: number,
  picked: { expiry?: string | null; primaryStrike?: number | null; secondStrike?: number | null } = {}) =>
  api<OptionLegPreview>(
    "execution",
    `/option-groups/preview-legs?segment=${exchange}&symbol=${encodeURIComponent(symbol)}&action=${action}&option_position_style=${style}&option_strike_moneyness=${moneyness}` +
      (spreadWidth != null ? `&spread_width=${spreadWidth}` : "") +
      (picked.expiry ? `&expiry=${encodeURIComponent(picked.expiry)}` : "") +
      (picked.primaryStrike != null ? `&primary_strike=${picked.primaryStrike}` : "") +
      (picked.secondStrike != null ? `&second_strike=${picked.secondStrike}` : ""),
  );

/** Today's 5-minute OI-sentiment readings for `symbol` (the bare underlying, not its resolved contract —
 * sentiment_history is keyed by the underlying). */
export const getSentimentHistory = (symbol: string) => api<SentimentHistoryDay>("marketData", `/options/sentiment-history?symbol=${encodeURIComponent(symbol)}`);

const ATR_INTERVALS = new Set(["1min", "3min", "5min", "15min", "25min", "30min", "60min"]);

/** Moves the stop or target of an open trade to a new price. A position's target has its own route; an
 * option group's stop and target are levels of the underlying. */
export async function moveOpenLevel(level: Pick<OpenLevel, "kind" | "field" | "tradeId">, price: number, interval?: string, note?: string): Promise<void> {
  // The chart interval the person trades on, so the server can judge a tight trail against that interval's ATR.
  const atr = interval && ATR_INTERVALS.has(interval) ? { atr_interval: interval } : {};
  // The person's own reason for the move: only a spot/future position keeps one (an option group's levels take none).
  const why = note?.trim() && level.kind === "position" ? { note: note.trim() } : {};
  const base = level.kind === "position" ? `/positions/${level.tradeId}` : `/option-groups/${level.tradeId}`;
  const [path, body] =
    level.kind === "position"
      ? level.field === "stop" ? [`${base}/stop-loss`, { stop_loss_price: price, ...atr, ...why }] : [`${base}/target`, { target_price: price, ...why }]
      : level.field === "stop" ? [`${base}/spot-stop-loss`, { spot_stop_loss_price: price, ...atr }] : [`${base}/spot-target`, { spot_target_price: price }];
  await api("execution", path, { method: "PUT", json: body });
}

/** One stop-loss / target move on a spot/future trade, with the person's own reason if they gave one (GET /positions/{id}/events). */
export type TradeEvent = {
  id: string;
  field: "stop_loss" | "target";
  move: string;
  source: "user" | "auto_trail" | "system";
  accepted: boolean;
  old_price: number | null;
  new_price: number | null;
  refused_reason: string | null;
  note: string | null;
  created_at: string;
};
export const listTradeEvents = (positionId: string) => api<TradeEvent[]>("execution", `/positions/${positionId}/events`);

/** Closes one spot/future position, with an optional note on why (kept as a review note on the trade). */
export const squareOffPosition = (positionId: string, note?: string) =>
  api("execution", `/positions/${positionId}/square-off${note?.trim() ? `?note=${encodeURIComponent(note.trim())}` : ""}`, { method: "POST" });

/** Switches the one-tap auto-trail of an open trade on or off: the stop stays put until the trade is one initial risk in profit,
 * then moves to breakeven and trails by an ATR multiple. `interval` is the chart interval the person trades on. */
export async function setAutoTrail(kind: "position" | "group", tradeId: string, enabled: boolean, interval?: string): Promise<void> {
  const base = kind === "position" ? `/positions/${tradeId}` : `/option-groups/${tradeId}`;
  await api("execution", `${base}/auto-trail`, { method: "PUT", json: { enabled, ...(interval && ATR_INTERVALS.has(interval) ? { interval } : {}) } });
}

/** Saves how the person felt about a closed trade (or clears it with null). Part of the same tags route as the setup tag. */
export async function setFeeling(kind: "position" | "group", tradeId: string, feeling: string | null): Promise<void> {
  const base = kind === "position" ? `/positions/${tradeId}` : `/option-groups/${tradeId}`;
  await api("execution", `${base}/tags`, { method: "PUT", json: { emotion_tag: feeling ?? "" } });
}

export const listWaitingOrders = () => api<PendingOrder[]>("execution", "/pending-orders?status=pending");
/** Moves a waiting order's trigger (the entry line), stop-loss or target; the server checks the three still make sense together. */
export const moveWaitingOrder = (id: string, field: "entry" | "stop" | "target", price: number) =>
  api<PendingOrder>("execution", `/pending-orders/${id}`, {
    method: "PATCH",
    json: field === "entry" ? { trigger_price: price } : field === "stop" ? { stop_loss_price: price } : { target_price: price },
  });
export const cancelWaitingOrder = (id: string) => api<PendingOrder>("execution", `/pending-orders/${id}`, { method: "DELETE" });

/** Extras for an order: the chart as planned, a finished PNG data URL taken just before the order is sent (drawings, indicators and the planned entry,
 * stop and target on it). It is kept with the trade as its plan at entry. */
export type PlaceExtras = { planPicture?: string | null };

export type PlaceResult = {
  ok: boolean;
  /** Plain-language outcome to show the person. */
  message: string;
  /** Something that did not go as planned but did not stop the order (e.g. a stop that would not attach). */
  warning?: string;
  kind: OrderRequest["kind"];
};

type Placed = { id?: string; status?: string; rejection_reason?: string | null };

/** Sends the order. A rejection from the server (an over-budget order, a stop on the wrong side)
 * comes back as a message, not a crash: the person sees why and can change the ticket. */
export async function placeOrder(req: OrderRequest, extras: PlaceExtras = {}): Promise<PlaceResult> {
  const picture = extras.planPicture || null;
  if (req.kind === "pending") {
    // A waiting order carries its plan picture; the server attaches it to the position when the order fills.
    const o = await api<PendingOrder>("execution", req.path, { method: "POST", json: picture ? { ...req.body, plan_snapshot_png_base64: picture } : req.body });
    if (o.fire_when_open) return { ok: true, kind: "pending", message: "Market is closed. The order waits and is placed when the market opens, at the latest prices. You can cancel it until then." };
    return { ok: true, kind: "pending", message: `Order waiting. It is placed when the price reaches ${o.trigger_price}. It stays armed for up to a day, even with the app closed.` };
  }
  const placed = await api<Placed>("execution", req.path, { method: "POST", json: req.body });
  if (placed.status === "REJECTED") return { ok: false, kind: req.kind, message: placed.rejection_reason ?? "The order was rejected." };

  // The plan picture is kept with the trade that has just opened. It never fails the order: the trade is placed either way, and the person is told.
  let pictureWarning: string | undefined;
  if (picture && placed.id) {
    const b = req.body as { price?: number; stop_loss_price?: number; target_price?: number };
    const levels = req.kind === "option" ? { entry: null, stop: req.stop, target: req.target } : { entry: b.price ?? null, stop: b.stop_loss_price ?? null, target: b.target_price ?? null };
    try {
      await uploadTradeSnapshot({ kind: req.kind === "option" ? "group" : "position", id: placed.id }, picture, { kind: "entry", caption: "The plan at entry", ...levels });
    } catch {
      pictureWarning = "The chart picture could not be saved with the trade. You can add one from the trade's Snapshots.";
    }
  }

  if (req.kind === "option" && placed.id) {
    // For an option the stop and target are levels of the underlying, attached right after it
    // opens - the combined (multi-leg) premium's own stop/target, when the Scan page's leg table
    // computed one from a %-of-max-profit/loss, are attached the same post-open way.
    const missed: string[] = [];
    if (req.stop != null) await api("execution", `/option-groups/${placed.id}/spot-stop-loss`, { method: "PUT", json: { spot_stop_loss_price: req.stop } }).catch(() => missed.push("stop-loss"));
    if (req.target != null) await api("execution", `/option-groups/${placed.id}/spot-target`, { method: "PUT", json: { spot_target_price: req.target } }).catch(() => missed.push("target"));
    if (req.combinedStop != null) await api("execution", `/option-groups/${placed.id}/stop-loss`, { method: "PUT", json: { stop_loss_price: req.combinedStop } }).catch(() => missed.push("combined stop-loss"));
    if (req.combinedTarget != null) await api("execution", `/option-groups/${placed.id}/target`, { method: "PUT", json: { target_price: req.combinedTarget } }).catch(() => missed.push("combined target"));
    if (missed.length) return { ok: true, kind: "option", message: "Paper order placed.", warning: [`The ${missed.join(" and ")} did not attach. Set it from Portfolio → Positions.`, pictureWarning].filter(Boolean).join(" ") };
  }
  return { ok: true, kind: req.kind, message: "Paper order placed.", ...(pictureWarning ? { warning: pictureWarning } : {}) };
}
