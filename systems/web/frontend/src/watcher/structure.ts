import type { Candle, Config, Trend } from "./types";

export type Swing = { i: number; kind: "high" | "low"; price: number; knownAt: number };

/** A candle whose high (low) is beyond that of `size` candles on each side. Known only once the last
 * candle to its right has closed (`knownAt`). Ordered by `knownAt`. */
export function findSwings(c: Candle[], size: number): Swing[] {
  const out: Swing[] = [];
  for (let i = size; i < c.length - size; i++) {
    const around = [...c.slice(i - size, i), ...c.slice(i + 1, i + size + 1)];
    if (around.every((x) => c[i].high > x.high)) out.push({ i, kind: "high", price: c[i].high, knownAt: i + size });
    if (around.every((x) => c[i].low < x.low)) out.push({ i, kind: "low", price: c[i].low, knownAt: i + size });
  }
  return out;
}

/** Structure as of the last candle.
 *  Down: a close below the last higher low, until a close above the last lower high. Up: the mirror.
 *  Sideways: no break yet in this history. Each level can be broken once. */
export function trendOf(c: Candle[], cfg: Config): Trend {
  const swings = findSwings(c, cfg.swingSize);
  let next = 0;
  let prevHigh: number | null = null;
  let prevLow: number | null = null;
  let lowerHigh: number | null = null;
  let higherLow: number | null = null;
  let state: Trend = "sideways";
  for (let i = 0; i < c.length; i++) {
    for (; next < swings.length && swings[next].knownAt <= i; next++) {
      const s = swings[next];
      if (s.kind === "high") {
        if (prevHigh !== null && s.price < prevHigh) lowerHigh = s.price;
        prevHigh = s.price;
      } else {
        if (prevLow !== null && s.price > prevLow) higherLow = s.price;
        prevLow = s.price;
      }
    }
    if (higherLow !== null && c[i].close < higherLow) {
      state = "down";
      higherLow = null;
    } else if (lowerHigh !== null && c[i].close > lowerHigh) {
      state = "up";
      lowerHigh = null;
    }
  }
  return state;
}

/** Lower high and lower low ("down"), higher high and higher low ("up"), from the last two known swings of each kind. */
export function swingDirection(c: Candle[], size: number): "up" | "down" | null {
  const swings = findSwings(c, size);
  const highs = swings.filter((s) => s.kind === "high").slice(-2);
  const lows = swings.filter((s) => s.kind === "low").slice(-2);
  if (highs.length < 2 || lows.length < 2) return null;
  if (highs[1].price > highs[0].price && lows[1].price > lows[0].price) return "up";
  if (highs[1].price < highs[0].price && lows[1].price < lows[0].price) return "down";
  return null;
}
