// Walks stored candles one closed 3m candle at a time, so nothing sees the future.
import { evaluate, type Setup, type Verdict } from "./setups";
import { chartZones } from "./zones";
import type { Candle, Config } from "./types";

const MIN = 60_000;
const ENTRY_WINDOW = 480; // one day of 3m candles
const STRUCTURE_WINDOW = 672; // seven days of 15m candles

export type Outcome = { result: "stop" | "target1" | "target1+2" | "target1+breakeven" | "open"; r: number | null };
export type Row = { bar: Candle; verdict: Verdict };

/** What happened after the entry, in multiples of the risk, before costs. When one candle spans both the
 * stop and a target, the stop is assumed to have come first. */
export function outcomeOf(s: Setup, after: Candle[]): Outcome {
  const long = s.direction === "long";
  const risk = Math.abs(s.entry - s.stop);
  const r = (price: number) => ((long ? price - s.entry : s.entry - price) / risk);
  const hit = (bar: Candle, price: number, favourable: boolean) => (long === favourable ? bar.high >= price : bar.low <= price);
  let booked = false;
  for (const bar of after) {
    if (!booked) {
      if (hit(bar, s.stop, false)) return { result: "stop", r: -1 };
      if (!hit(bar, s.target1, true)) continue;
      if (s.target2 === null) return { result: "target1", r: r(s.target1) };
      booked = true;
      if (!hit(bar, s.target2, true)) continue;
    } else if (hit(bar, s.entry, false)) return { result: "target1+breakeven", r: r(s.target1) / 2 };
    if (hit(bar, s.target2!, true)) return { result: "target1+2", r: (r(s.target1) + r(s.target2!)) / 2 };
  }
  return { result: "open", r: null };
}

/** `structure` must reach back before `entry` for the 15m trend and zones. OI and option-chain levels
 * have no stored history, so both are unavailable here. */
export function replay(symbol: string, entry: Candle[], structure: Candle[], cfg: Config, fromT: number): Row[] {
  const rows: Row[] = [];
  let closed15 = 0;
  let zones = chartZones([]);
  let zonesAt = -1;
  for (let i = 0; i < entry.length; i++) {
    const bar = entry[i];
    if (bar.t < fromT) continue;
    while (closed15 < structure.length && structure[closed15].t + 15 * MIN <= bar.t + 3 * MIN) closed15++;
    const higher = structure.slice(Math.max(0, closed15 - STRUCTURE_WINDOW), closed15);
    if (zonesAt !== closed15) {
      zones = chartZones(higher);
      zonesAt = closed15;
    }
    const x = { symbol, entry: entry.slice(Math.max(0, i + 1 - ENTRY_WINDOW), i + 1), structure: higher, zones, levels: [], oi: null };
    rows.push({ bar, verdict: evaluate(x, cfg) });
  }
  return rows;
}
