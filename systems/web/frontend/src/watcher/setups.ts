import { findBlocks, type Block } from "./blocks";
import { findSwings, swingDirection, trendOf } from "./structure";
import type { Candle, Config, Direction, Level, Oi, Trend, Zone } from "./types";

export type Setup = {
  id: string;
  type: "standard" | "block_retest";
  grade: "A" | "B";
  direction: Direction;
  barT: number;
  passed: { trend: boolean; location: boolean; rejection: boolean; oi: boolean };
  entry: number;
  stop: number;
  target1: number;
  target2: number | null;
  /** Reward to risk at Target 1 from the entry reference; the order gate re-measures it from the fill. */
  rr: number;
};

export type Inputs = {
  symbol: string;
  /** Closed candles only, oldest first. The last 3m candle is the one judged. */
  entry: Candle[];
  structure: Candle[];
  zones: Zone[];
  levels: Level[];
  oi: Oi;
};

export type Verdict = { trend15: Trend; trend3: Trend; blocks: Block[]; setup: Setup | null; reason: string };

function targets(x: Inputs, cfg: Config, direction: Direction, entry: number) {
  const long = direction === "long";
  const beyond = (price: number) => (long ? price > entry : price < entry);
  const nearest = (prices: number[]) => (prices.length ? (long ? Math.min(...prices) : Math.max(...prices)) : null);
  const kind = long ? "high" : "low";
  const from = x.entry.length - cfg.target1Lookback;
  const target1 = nearest(findSwings(x.entry, cfg.swingSize).filter((s) => s.kind === kind && s.i >= from && beyond(s.price)).map((s) => s.price));
  if (target1 === null) return null;

  const swing = findSwings(x.structure, cfg.swingSize).filter((s) => s.kind === kind && beyond(s.price)).pop();
  // The next opposing zone ahead of the entry; its far edge.
  const ahead = x.zones.filter((z) => z.kind === (long ? "supply" : "demand") && beyond(long ? z.low : z.high));
  ahead.sort((a, b) => (long ? a.low - b.low : b.high - a.high));
  const far = ahead.length ? (long ? ahead[0].high : ahead[0].low) : null;
  const t2 = nearest([swing?.price, far].filter((p): p is number => p != null));
  const target2 = t2 !== null && (long ? t2 > target1 : t2 < target1) ? t2 : null;
  return { target1, target2 };
}

/** Did the candle trade into a zone or level on the trade's side (location), and close back out of it (rejection)? */
function atLocation(x: Inputs, direction: Direction, bar: Candle) {
  const long = direction === "long";
  const areas = [
    ...x.zones.filter((z) => z.kind === (long ? "demand" : "supply")),
    ...x.levels.filter((l) => l.kind === (long ? "support" : "resistance")).map((l) => ({ low: l.price, high: l.price })),
  ];
  const touched = areas.filter((a) => bar.low <= a.high && bar.high >= a.low);
  return { location: touched.length > 0, rejection: touched.some((a) => (long ? bar.close > a.high : bar.close < a.low)) };
}

export function evaluate(x: Inputs, cfg: Config): Verdict {
  const trend15 = trendOf(x.structure, cfg);
  const trend3 = trendOf(x.entry, cfg);
  const blocks = findBlocks(x.entry, cfg);
  const none = (reason: string): Verdict => ({ trend15, trend3, blocks, setup: null, reason });
  const bar = x.entry[x.entry.length - 1];
  if (!bar) return none("no candles");
  if (trend15 === "sideways") return none("15m is sideways");

  const swings3 = swingDirection(x.entry, cfg.swingSize);
  const withTrend: Direction = trend15 === "up" ? "long" : "short";
  const oiAgrees = (d: Direction) => x.oi !== null && (d === "long" ? x.oi.putPct > x.oi.callPct : x.oi.callPct > x.oi.putPct);

  // Order block retest first: a retest stays grade B even when all four standard conditions also hold.
  let found: Omit<Setup, "entry" | "stop" | "target1" | "target2" | "rr" | "barT"> | null = null;
  for (const b of blocks) {
    if (b.end?.how !== "rejected" || b.end.t !== bar.t) continue;
    const direction: Direction = b.side === "bullish" ? "long" : "short";
    const counter = direction !== withTrend;
    if (counter && !cfg.counterTrendRetests) continue;
    if (swings3 !== (direction === "long" ? "up" : "down")) continue;
    found = {
      id: `${x.symbol}:block:${b.originT}`, type: "block_retest", grade: "B", direction,
      passed: { trend: !counter, location: true, rejection: true, oi: oiAgrees(direction) },
    };
  }

  if (!found) {
    const want = trend15 === "up" ? "up" : "down";
    if (trend3 !== want) return none(`15m is ${trend15}, 3m is ${trend3}`);
    const { location, rejection } = atLocation(x, withTrend, bar);
    if (!rejection) return none(location ? "at a zone, no rejection" : "not at a zone or level");
    const passed = { trend: true, location, rejection, oi: oiAgrees(withTrend) };
    found = { id: `${x.symbol}:standard:${withTrend}:${bar.t}`, type: "standard", grade: passed.oi ? "A" : "B", direction: withTrend, passed };
  }

  const long = found.direction === "long";
  const entry = bar.close;
  const stop = long ? bar.low : bar.high;
  const t = targets(x, cfg, found.direction, entry);
  if (!t) return none("no 3m swing beyond the entry to target");
  const risk = Math.abs(entry - stop);
  if (risk === 0) return none("entry is at the stop");
  const rr = Math.round((Math.abs(t.target1 - entry) / risk) * 100) / 100;
  return { trend15, trend3, blocks, reason: `grade ${found.grade} ${found.direction} (${found.type})`, setup: { ...found, barT: bar.t, entry, stop, ...t, rr } };
}
