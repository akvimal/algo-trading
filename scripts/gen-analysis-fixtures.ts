// Records what the browser watcher's findSwings returns on fixed candles, for market-data's Python port
// (systems/market-data/backend/tests/test_analysis.py). Rerun after changing watcher/structure.ts or DEFAULT_CONFIG.swingSize:
//   cd systems/web/frontend && npx vite-node ../../../scripts/gen-analysis-fixtures.ts
import { writeFileSync } from "node:fs";
import recorded from "../systems/web/frontend/src/watcher/fixtures/btcusd-2026-12-16.json";
import { findSwings } from "../systems/web/frontend/src/watcher/structure";
import { DEFAULT_CONFIG, type Candle } from "../systems/web/frontend/src/watcher/types";

/** A repeatable random walk with an occasional large candle, so there are plenty of swings. */
function walk(seed: number, n: number): Candle[] {
  let s = seed;
  const rnd = () => (s = (s * 48271) % 2147483647) / 2147483647;
  const r = (x: number) => Math.round(x * 20) / 20;
  let price = 51000;
  return Array.from({ length: n }, (_, i) => {
    const open = price;
    const close = r(open + (rnd() - 0.5) * (rnd() < 0.08 ? 240 : 30));
    price = close;
    return { t: i * 60_000, open, high: r(Math.max(open, close) + rnd() * 12), low: r(Math.min(open, close) - rnd() * 12), close };
  });
}

const real = (Object.values(recorded as Record<string, unknown>).find(Array.isArray) ?? recorded) as unknown[];
const series: Record<string, Candle[]> = { walk_1: walk(1, 400), walk_2: walk(7, 400), walk_3: walk(1234, 400) };
if (Array.isArray(real) && typeof (real[0] as Candle)?.close === "number") series.btcusd = (real as Candle[]).slice(-400);

const out = Object.fromEntries(
  Object.entries(series).map(([name, c]) => [
    name,
    {
      candles: c.map((x) => [x.t, x.open, x.high, x.low, x.close]),
      swings: findSwings(c, DEFAULT_CONFIG.swingSize).map((x) => [x.i, x.kind, x.price, x.knownAt]),
    },
  ]),
);
writeFileSync(new URL("../systems/market-data/backend/tests/fixtures/analysis_ts_parity.json", import.meta.url), JSON.stringify(out) + "\n");
for (const [name, v] of Object.entries(out)) console.log(name, v.candles.length, "candles", v.swings.length, "swings");
