import type { Account, OptionGroup, Position, Segment } from "../api/types";
import { istDayKey, isToday } from "../format";
import { marketIsOpen } from "../pages/marketHours";
import { openGroups, openPositions } from "../pages/todayModel";

/** What the open trades lose if every stop is hit. `unpriced` are the ones whose loss is not a known rupee figure (no stop, or an option
 * stopped on the underlying's price only), so the amount is never read as the whole risk when it is not. */
export function openRisk(positions: Position[], groups: OptionGroup[]): { amount: number; unpriced: number } {
  let amount = 0;
  let unpriced = 0;
  for (const p of openPositions(positions)) {
    const fx = p.currency === "USD" ? p.fx : 1;
    if (p.stop_loss_price == null || fx == null) unpriced += 1;
    else amount += Math.max(0, (p.entry_price - p.stop_loss_price) * (p.action === "BUY" ? 1 : -1)) * p.quantity * fx;
  }
  for (const g of openGroups(groups)) {
    const fx = g.currency === "USD" ? g.fx : 1;
    const quantity = g.legs?.[0]?.quantity ?? g.quantity;
    if (g.combined_stop_loss_price == null || g.net_debit == null || g.net_debit <= g.combined_stop_loss_price || fx == null) unpriced += 1;
    else amount += (g.net_debit - g.combined_stop_loss_price) * quantity * fx;
  }
  return { amount, unpriced };
}

/** The market closest to its daily loss limit. Counted the way execution enforces the cap: today's booked P&L of position rows (option
 * legs included) in that market's own currency, leaving out the positional book and the watch job's trades. */
export function lossUsed(accounts: Account[], positions: Position[], now: Date = new Date()): { segment: Segment; fraction: number } | null {
  let worst: { segment: Segment; fraction: number } | null = null;
  for (const a of accounts) {
    if (a.max_daily_loss == null || a.max_daily_loss <= 0) continue;
    const realized = positions
      .filter((p) => p.segment === a.segment && p.status === "CLOSED" && isToday(p.exit_time, now) && p.horizon !== "positional" && !p.source?.startsWith("agent"))
      .reduce((sum, p) => sum + (p.pnl_native ?? p.pnl ?? 0), 0);
    const fraction = Math.max(0, -realized) / a.max_daily_loss;
    if (!worst || fraction > worst.fraction) worst = { segment: a.segment, fraction };
  }
  return worst;
}

/** The close the shown price should be compared with. On a weekend or holiday the price still is the last session's close, so the
 * comparison is with the day before that. */
export function previousClose(daily: { timestamp: string; close: number }[], ltp: number, now: Date = new Date()): number | null {
  const today = istDayKey(now);
  const before = daily.filter((c) => c.timestamp.slice(0, 10) < today);
  const last = before[before.length - 1];
  if (!last) return null;
  const tradedToday = daily.some((c) => c.timestamp.slice(0, 10) === today);
  if (!tradedToday && Math.abs(ltp / last.close - 1) < 0.0001) return before[before.length - 2]?.close ?? null;
  return last.close;
}

export function dayChangePct(ltp: number, previous: number | null): number | null {
  return previous ? (ltp / previous - 1) * 100 : null;
}

/** Time left in the NSE session, or null when it is closed. Holidays are not known here (see marketHours). */
export function sessionLeft(now: Date = new Date()): string | null {
  if (!marketIsOpen("NSE", now)) return null;
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(now);
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value ?? 0);
  const left = 15 * 60 + 30 - ((get("hour") % 24) * 60 + get("minute"));
  return left >= 60 ? `${Math.floor(left / 60)}h ${String(left % 60).padStart(2, "0")}m` : `${left}m`;
}

export function tokenState(expiresAt: string | null | undefined, now: Date = new Date()): { label: string; tone: "ok" | "warn" | "bad" } | null {
  if (!expiresAt) return null;
  const hours = (Date.parse(expiresAt) - now.getTime()) / 3_600_000;
  if (hours <= 0) return { label: "token expired", tone: "bad" };
  return { label: `token ${Math.max(1, Math.floor(hours))}h`, tone: hours < 3 ? "warn" : "ok" };
}
