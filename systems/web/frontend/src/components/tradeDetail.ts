import type { OptionGroup, Position } from "../api/types";

export type TradeDetail = { contract: string; qty: number | null; entry: number | null; exit: number | null; held: string | null; r: number | null; entryTime?: string; minutes?: number | null };

const EXPIRY = /^(\d{2})([A-Za-z]{3})\d{4}$/;

/** "NIFTY-29Dec2026-25300-CE" reads as "NIFTY 29 Dec 25300 CE"; a spread's two strikes share one line. Anything else is shown as it is. */
export function contractName(symbols: string[], fallback: string): string {
  const parts = symbols.map((s) => s.split("-"));
  const [first] = parts;
  const expiry = first && first.length >= 3 ? EXPIRY.exec(first[1]) : null;
  if (!first || !expiry) return symbols.length === 1 ? symbols[0] : fallback;
  const head = `${first[0]} ${expiry[1]} ${expiry[2]}`;
  if (first.length === 3) return `${head} ${first[2]}`;
  const strikes = [...new Set(parts.map((p) => p[2]))].sort((a, b) => Number(a) - Number(b));
  const kinds = [...new Set(parts.map((p) => p[3]))];
  return `${head} ${strikes.join("/")} ${kinds.join("/")}`;
}

export function heldFor(from: string | null | undefined, to: string | null | undefined): string | null {
  if (!from || !to) return null;
  const minutes = Math.max(0, Math.round((Date.parse(to) - Date.parse(from)) / 60_000));
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
  return `${Math.floor(minutes / (24 * 60))}d ${Math.floor((minutes % (24 * 60)) / 60)}h`;
}

const minutesHeld = (from: string | null | undefined, to: string | null | undefined): number | null =>
  from && to ? Math.max(0, (Date.parse(to) - Date.parse(from)) / 60_000) : null;

/** Profit in units of what was risked at entry. Worked in the trade's own currency, so a crypto trade needs no rate. */
function rMultiple(pnl: number | null | undefined, entry: number, stop: number | null | undefined, quantity: number): number | null {
  if (pnl == null || stop == null) return null;
  const risk = Math.abs(entry - stop) * quantity;
  return risk > 0 ? pnl / risk : null;
}

export function positionDetail(p: Position): TradeDetail {
  return {
    contract: contractName([p.symbol], p.symbol),
    qty: p.quantity,
    entry: p.entry_price,
    exit: p.exit_price,
    held: heldFor(p.entry_time, p.exit_time),
    entryTime: p.entry_time,
    minutes: minutesHeld(p.entry_time, p.exit_time),
    r: rMultiple(p.pnl_native ?? p.pnl, p.entry_price, p.initial_stop_loss_price, p.quantity),
  };
}

export function groupDetail(g: OptionGroup): TradeDetail {
  const legs = g.legs ?? [];
  const qty = legs[0]?.quantity ?? g.quantity;
  const net = (price: (l: (typeof legs)[number]) => number | null) =>
    legs.length === 0 || legs.some((l) => price(l) == null) ? null : Math.abs(legs.reduce((sum, l) => sum + (l.action === "BUY" ? 1 : -1) * price(l)!, 0));
  // Only a stop on the premium says what was at risk; a stop on the underlying's price does not.
  const stop = g.net_debit != null && g.combined_stop_loss_price != null && g.net_debit > g.combined_stop_loss_price ? g.combined_stop_loss_price : null;
  return {
    contract: contractName(legs.map((l) => l.symbol), g.underlying_symbol),
    qty,
    entry: net((l) => l.entry_price),
    exit: net((l) => l.exit_price),
    held: heldFor(g.entry_time, g.exit_time),
    entryTime: g.entry_time,
    minutes: minutesHeld(g.entry_time, g.exit_time),
    r: rMultiple(g.pnl_native ?? g.pnl, g.net_debit ?? 0, stop, qty),
  };
}
