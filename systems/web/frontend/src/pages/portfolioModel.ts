import { istDayKey } from "../format";
import { groupDetail, positionDetail, type TradeDetail } from "../components/tradeDetail";
import type { EquityPoint, EquityStats, LiveEligibility, OptionGroup, Position, Requirement, RootCause, Segment } from "../api/types";

export type CurvePoint = { date: string; equity: number };

const DAY_MS = 86_400_000;

function nextDay(ymd: string): string {
  return new Date(Date.parse(`${ymd}T00:00:00Z`) + DAY_MS).toISOString().slice(0, 10);
}

/** The equity snapshots are SPARSE (a day with nothing open and no balance change has no
 * row), so the curve carries the last known value forward. Only the current curve counts:
 * anything before `since` (the latest reset) belongs to an earlier account life. */
export function fillEquityCurve(points: EquityPoint[], since?: string | null, through?: string): CurvePoint[] {
  const sorted = [...points]
    .filter((p) => !since || p.snapshot_date >= since)
    .sort((a, b) => a.snapshot_date.localeCompare(b.snapshot_date));
  if (sorted.length === 0) return [];
  const byDate = new Map(sorted.map((p) => [p.snapshot_date, p.equity]));
  const last = through && through > sorted[sorted.length - 1].snapshot_date ? through : sorted[sorted.length - 1].snapshot_date;
  const out: CurvePoint[] = [];
  let carry = sorted[0].equity;
  for (let day = sorted[0].snapshot_date; day <= last; day = nextDay(day)) {
    carry = byDate.get(day) ?? carry;
    out.push({ date: day, equity: carry });
  }
  return out;
}

/** Profit or loss of the curve against where it started: the headline number. */
export function curveChange(stats: EquityStats | null): { amount: number; pct: number } | null {
  if (!stats) return null;
  return { amount: stats.latest_equity - stats.baseline, pct: stats.return_pct };
}

export type Trade = {
  id: string;
  kind: "position" | "group";
  symbol: string;
  action: "BUY" | "SELL";
  pnl: number;
  exitTime: string;
  exitReason: string | null;
  setupTag: string | null;
  confidence: number | null;
  rootCause: RootCause | null;
  mistakeTags: string[];
  notes: string | null;
  reviewed: boolean;
  violation: boolean | null;
  charges: number | null;
  autoTraded: boolean;
  segment: Segment;
  /** Opened by hand (no strategy behind it): only these have a discipline review. */
  manual: boolean;
  reviewNotes: string | null;
  detail?: TradeDetail;
};

/** Closed trades as a person thinks of them: an option group is ONE trade (its legs are
 * Position rows too and must never appear alongside it), rejected orders are not trades. */
export function closedTrades(positions: Position[], groups: OptionGroup[], fallbackSegment: Segment = "NSE"): Trade[] {
  const trades: Trade[] = [];
  for (const p of positions) {
    if (p.status !== "CLOSED" || p.option_group_id != null || !p.exit_time) continue;
    trades.push({
      id: p.id, kind: "position", symbol: p.symbol, action: p.action, pnl: p.pnl ?? 0, exitTime: p.exit_time,
      exitReason: p.exit_reason ?? null, setupTag: p.setup_tag ?? null, confidence: p.confidence ?? null, rootCause: p.root_cause ?? null, mistakeTags: p.mistake_tags ?? [], notes: p.notes ?? null,
      reviewed: p.reviewed_at != null, violation: p.review_violation ?? null, charges: p.charges ?? null, autoTraded: Boolean(p.auto_traded),
      segment: p.segment, manual: p.strategy_id == null, reviewNotes: p.review_notes ?? null, detail: positionDetail(p),
    });
  }
  for (const g of groups) {
    if (g.status !== "CLOSED" || !g.exit_time) continue;
    trades.push({
      id: g.id, kind: "group", symbol: g.underlying_symbol, action: g.action, pnl: g.pnl ?? 0, exitTime: g.exit_time,
      exitReason: g.exit_reason ?? null, setupTag: g.setup_tag ?? null, confidence: g.confidence ?? null, rootCause: g.root_cause ?? null, mistakeTags: g.mistake_tags ?? [], notes: g.notes ?? null,
      reviewed: g.reviewed_at != null, violation: g.review_violation ?? null, charges: g.charges ?? null, autoTraded: Boolean(g.auto_traded),
      segment: g.segment ?? fallbackSegment, manual: g.strategy_id == null, reviewNotes: g.review_notes ?? null, detail: groupDetail(g),
    });
  }
  return trades.sort((a, b) => b.exitTime.localeCompare(a.exitTime));
}

export type SetupRow = { tag: string; trades: number; winRatePct: number; totalPnl: number; avgPnl: number };

export const UNTAGGED = "Untagged";

/** Performance by the setup tag chosen on the ticket. Most-traded first, so the setup that
 * actually matters is at the top; a tag someone never used simply does not appear. */
export function bySetup(trades: Trade[]): SetupRow[] {
  const groups = new Map<string, Trade[]>();
  for (const t of trades) {
    const key = t.setupTag?.trim() || UNTAGGED;
    groups.set(key, [...(groups.get(key) ?? []), t]);
  }
  return [...groups.entries()]
    .map(([tag, ts]) => {
      const total = ts.reduce((sum, t) => sum + t.pnl, 0);
      return {
        tag, trades: ts.length, winRatePct: (ts.filter((t) => t.pnl > 0).length / ts.length) * 100, totalPnl: total, avgPnl: total / ts.length,
      };
    })
    .sort((a, b) => b.trades - a.trades || a.tag.localeCompare(b.tag));
}

/** Trades the person should still review. Anything a strategy or the auto-trader opened is
 * not reviewed by hand (the server refuses it), so it never counts as owed. */
/** Closed manual trades still owing a review: the plan review, or the one-tap "what went wrong" (a root cause) that the results by cause run on.
 * `onPlan` holds the ids of trades that went to plan (a stop, a target, the minimum reward-to-risk, no mistake found): they need no review. */
export function unreviewed(trades: Trade[], onPlan?: ReadonlySet<string>): Trade[] {
  return trades.filter((t) => (!t.reviewed || t.rootCause == null) && t.manual && !t.autoTraded && !(t.rootCause == null && onPlan?.has(t.id)));
}

export type Graduation = { met: number; total: number; unmet: Requirement[]; eligible: boolean; enforced: boolean };

export function graduation(e: LiveEligibility): Graduation {
  const unmet = e.requirements.filter((r) => !r.met);
  return { met: e.requirements.length - unmet.length, total: e.requirements.length, unmet, eligible: e.eligible, enforced: e.enforced };
}

export type DisciplineBand = "none" | "low" | "fair" | "good";

/** Plain-language band for the 0-100 score; null score (fewer than 5 trades) is "none", not zero. */
export function disciplineBand(score: number | null): DisciplineBand {
  if (score == null) return "none";
  if (score >= 75) return "good";
  if (score >= 50) return "fair";
  return "low";
}

export type HistoryFilter = { symbol: string; result: "all" | "win" | "loss"; from: string; to: string };
export const NO_FILTER: HistoryFilter = { symbol: "", result: "all", from: "", to: "" };

/** Dates are IST trading days, both ends included. */
export function filterTrades(trades: Trade[], f: HistoryFilter): Trade[] {
  const symbol = f.symbol.trim().toUpperCase();
  return trades.filter((t) => {
    const day = istDayKey(t.exitTime);
    if (symbol && !(t.detail?.contract ?? t.symbol).toUpperCase().includes(symbol)) return false;
    if (f.result === "win" && !(t.pnl > 0)) return false;
    if (f.result === "loss" && !(t.pnl < 0)) return false;
    return (!f.from || day >= f.from) && (!f.to || day <= f.to);
  });
}

/** A spreadsheet reads a cell starting with = + - @ as a formula, so typed text is prefixed with a quote. Numbers are left as numbers. */
export function csvCell(value: string | number | null | undefined): string {
  if (value == null) return "";
  if (typeof value === "number") return String(value);
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

export function tradesCsv(trades: Trade[]): string {
  const head = ["Closed", "Contract", "Direction", "Qty", "Entry", "Exit", "Held", "R", "Net P&L (INR)", "Costs", "Exit reason", "Setup"];
  const rows = trades.map((t) => [
    t.exitTime, t.detail?.contract ?? t.symbol, t.action, t.detail?.qty, t.detail?.entry, t.detail?.exit, t.detail?.held,
    t.detail?.r == null ? null : Math.round(t.detail.r * 100) / 100, t.pnl, t.charges, t.exitReason, t.setupTag,
  ]);
  return [head, ...rows].map((r) => r.map(csvCell).join(",")).join("\r\n");
}

export type Bucket = { label: string; trades: number; wins: number; pnl: number };

function bucketed(trades: Trade[], labels: string[], of: (t: Trade) => string | null): Bucket[] {
  const rows = new Map(labels.map((label) => [label, { label, trades: 0, wins: 0, pnl: 0 }]));
  for (const t of trades) {
    const row = rows.get(of(t) ?? "");
    if (!row) continue;
    row.trades += 1;
    if (t.pnl > 0) row.wins += 1;
    row.pnl += t.pnl;
  }
  return [...rows.values()].filter((r) => r.trades > 0);
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const HOLDS: [string, number][] = [["Under 5 min", 5], ["5–30 min", 30], ["30 min–2 h", 120], ["2 h to a day", 1440], ["Over a day", Infinity]];
const R_BANDS: [string, number][] = [["Worse than −1R", -1], ["−1R to 0", 0], ["0 to 1R", 1], ["1R to 2R", 2], ["2R and more", Infinity]];
const HOURS = Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, "0")}:00`);

function istParts(iso: string): { weekday: string; hour: string } {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", hour12: false }).formatToParts(new Date(iso));
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return { weekday: get("weekday"), hour: `${String(Number(get("hour")) % 24).padStart(2, "0")}:00` };
}

/** Where the money was made and lost. Weekday and hour are IST, of the ENTRY (when the decision was taken); R needs a known risk. */
export function breakdowns(trades: Trade[]): { title: string; rows: Bucket[] }[] {
  const at = (t: Trade) => istParts(t.detail?.entryTime ?? t.exitTime);
  return [
    { title: "By weekday", rows: bucketed(trades, WEEKDAYS, (t) => at(t).weekday) },
    { title: "By hour of entry", rows: bucketed(trades, HOURS, (t) => at(t).hour) },
    {
      title: "By holding time",
      rows: bucketed(trades, HOLDS.map((h) => h[0]), (t) => (t.detail?.minutes == null ? null : HOLDS.find((h) => t.detail!.minutes! < h[1])![0])),
    },
    {
      title: "R distribution",
      rows: bucketed(trades, R_BANDS.map((b) => b[0]), (t) => (t.detail?.r == null ? null : R_BANDS.find((b) => t.detail!.r! < b[1])![0])),
    },
  ].filter((b) => b.rows.length > 0);
}

/** Net result of each IST day in the month of the latest trade, for the calendar. */
export function monthCalendar(trades: Trade[]): { month: string; blanks: number; days: { date: string; day: number; pnl: number | null }[] } | null {
  if (trades.length === 0) return null;
  const byDay = new Map<string, number>();
  for (const t of trades) byDay.set(istDayKey(t.exitTime), (byDay.get(istDayKey(t.exitTime)) ?? 0) + t.pnl);
  const month = [...byDay.keys()].sort().pop()!.slice(0, 7);
  const [y, m] = month.split("-").map(Number);
  const length = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const blanks = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7; // weeks start on Monday
  const days = Array.from({ length }, (_, i) => {
    const date = `${month}-${String(i + 1).padStart(2, "0")}`;
    return { date, day: i + 1, pnl: byDay.get(date) ?? null };
  });
  return { month, blanks, days };
}
