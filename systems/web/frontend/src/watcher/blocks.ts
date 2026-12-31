import { findSwings, type Swing } from "./structure";
import type { Candle, Config } from "./types";

export type Block = {
  side: "bullish" | "bearish";
  low: number;
  high: number;
  originT: number;
  imbalanceT: number;
  /** How and when it ended; null while still live. */
  end: { how: "rejected" | "left" | "cancelled" | "expired"; t: number } | null;
};

const body = (c: Candle) => Math.abs(c.close - c.open);

/** "bullish" / "bearish" if candle `i` is an imbalance candle: a large body, mostly body, closing beyond
 * the most recent known swing on the other side. */
export function imbalanceAt(c: Candle[], i: number, swings: Swing[], cfg: Config): "bullish" | "bearish" | null {
  const n = cfg.averageBodyCandles;
  if (i < n) return null;
  const average = c.slice(i - n, i).reduce((sum, x) => sum + body(x), 0) / n;
  const b = body(c[i]);
  if (b <= 0 || b < cfg.imbalanceBodyMultiple * average || b < cfg.imbalanceBodyShare * (c[i].high - c[i].low)) return null;
  const up = c[i].close > c[i].open;
  const kind = up ? "high" : "low";
  let level: number | null = null;
  for (const s of swings) if (s.kind === kind && s.knownAt < i) level = s.price;
  if (level === null || (up ? c[i].close <= level : c[i].close >= level)) return null;
  return up ? "bullish" : "bearish";
}

/** Every order block in the series with its life so far. A block gives one retest: the visit starts with
 * the first candle that trades into it and ends with a close back out on the trade side ("rejected") or a
 * candle that no longer touches it ("left"). A close beyond the far edge cancels it. */
export function findBlocks(c: Candle[], cfg: Config): Block[] {
  const swings = findSwings(c, cfg.swingSize);
  const out: Block[] = [];
  for (let i = 1; i < c.length; i++) {
    const side = imbalanceAt(c, i, swings, cfg);
    if (!side) continue;
    const ob = c[i - 1];
    const block: Block = { side, low: ob.low, high: ob.high, originT: ob.t, imbalanceT: c[i].t, end: null };
    const bull = side === "bullish";
    let visiting = false;
    for (let k = i + 1; k < c.length && !block.end; k++) {
      const bar = c[k];
      if (k - i > cfg.blockExpiry) block.end = { how: "expired", t: bar.t };
      else if (bull ? bar.close < block.low : bar.close > block.high) block.end = { how: "cancelled", t: bar.t };
      else if (bar.low <= block.high && bar.high >= block.low) {
        visiting = true;
        if (bull ? bar.close > block.high : bar.close < block.low) block.end = { how: "rejected", t: bar.t };
      } else if (visiting) block.end = { how: "left", t: bar.t };
    }
    out.push(block);
  }
  return out;
}
