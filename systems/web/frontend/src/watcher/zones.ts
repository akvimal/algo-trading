// The 15m demand and supply zones the chart's structure overlay draws. A port of market-data's
// app/domain/order_blocks.py detect_order_blocks with its default settings (wick zones, no breakers),
// needed because GET /order-blocks cannot answer "as of" a past candle. The replay tool checks this
// port against that endpoint on every run.
import type { Candle, Zone } from "./types";

export function chartZones(c: Candle[], lookback = 20, maxZones = 8): Zone[] {
  const found: { zone: Zone; breakIdx: number }[] = [];
  for (let i = lookback; i < c.length; i++) {
    const prior = c.slice(i - lookback, i);
    const bullish = c[i].close > Math.max(...prior.map((x) => x.high));
    const bearish = c[i].close < Math.min(...prior.map((x) => x.low));
    if (!bullish && !bearish) continue;
    let ob = -1;
    for (let j = i - 1; j >= i - lookback && j >= 0; j--) {
      if (bullish ? c[j].close < c[j].open : c[j].close > c[j].open) {
        ob = j;
        break;
      }
    }
    if (ob < 0 || c[ob].high <= c[ob].low) continue;
    const zone: Zone = { kind: bullish ? "demand" : "supply", low: c[ob].low, high: c[ob].high, originT: c[ob].t };
    const broken = c.slice(i + 1).some((x) => (bullish ? x.close < zone.low : x.close > zone.high));
    if (!broken) found.push({ zone, breakIdx: i });
  }
  // Newest first, dropping any that overlaps a newer zone of the same kind.
  found.sort((a, b) => b.breakIdx - a.breakIdx);
  const kept: Zone[] = [];
  for (const { zone } of found) {
    if (!kept.some((k) => k.kind === zone.kind && k.high >= zone.low && k.low <= zone.high)) kept.push(zone);
    if (kept.length >= maxZones) break;
  }
  return kept.sort((a, b) => a.originT - b.originT);
}
