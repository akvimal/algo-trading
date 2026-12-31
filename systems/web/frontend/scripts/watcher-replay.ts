// Replays stored candles through the watcher's rules. Reads market-data only; writes nothing but --save.
//   npx vite-node scripts/watcher-replay.ts -- --from 2026-12-16 --to 2026-12-16 [--symbol BTCUSD]
//     [--counter] [--swing 2] [--body 1.5] [--expiry 20] [--show 15:24,17:06] [--save file.json]
import { writeFileSync } from "node:fs";
import { outcomeOf, replay } from "../src/watcher/replay";
import { DEFAULT_CONFIG, type Candle, type Config } from "../src/watcher/types";
import { chartZones } from "../src/watcher/zones";

const args = process.argv.slice(2);
const opt = (name: string, fallback: string) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : fallback;
};
const base = process.env.MARKET_DATA_URL ?? "http://localhost:8001";
const symbol = opt("symbol", "BTCUSD");
const from = opt("from", "2026-12-16");
const to = opt("to", from);
const cfg: Config = {
  ...DEFAULT_CONFIG,
  counterTrendRetests: args.includes("--counter"),
  swingSize: Number(opt("swing", "2")),
  imbalanceBodyMultiple: Number(opt("body", "1.5")),
  blockExpiry: Number(opt("expiry", "20")),
};

async function get(path: string, params: Record<string, string>) {
  const res = await fetch(`${base}${path}?${new URLSearchParams({ exchange: "CRYPTO", symbol, ...params })}`);
  if (!res.ok) throw new Error(`${path}: ${res.status} ${await res.text()}`);
  return res.json();
}
const candles = async (interval: string, start: string): Promise<Candle[]> =>
  (await get("/candles/history", { interval, from: start, to })).map((r: any) => ({ t: Date.parse(r.timestamp), open: r.open, high: r.high, low: r.low, close: r.close }));
const back = (days: number) => new Date(Date.parse(from) - days * 86_400_000).toISOString().slice(0, 10);
const time = (t: number) => new Date(t + 5.5 * 3_600_000).toISOString().slice(5, 16).replace("T", " ");

const entry = await candles("3min", back(1));
const structure = await candles("15min", back(7));

// The zone port must agree with what the chart draws.
const drawn = (await get("/order-blocks", { interval: "15min", from: back(7), to })).order_blocks;
const ported = chartZones(structure);
const key = (low: number, high: number) => `${low}-${high}`;
const a = drawn.map((z: any) => key(Math.min(z.proximal, z.distal), Math.max(z.proximal, z.distal))).join(" ");
const b = ported.map((z) => key(z.low, z.high)).join(" ");
console.log(a === b ? `zones match the chart (${ported.length})` : `ZONES DIFFER\n chart: ${a}\n port:  ${b}`);

const rows = replay(symbol, entry, structure, cfg, Date.parse(`${from}T00:00:00+05:30`));
const show = opt("show", "").split(",").filter(Boolean);
for (const { bar, verdict: v } of rows) {
  if (show.includes(time(bar.t).slice(6))) console.log(time(bar.t), bar.open, bar.high, bar.low, bar.close, "| 15m", v.trend15, "3m", v.trend3, "|", v.reason);
}

console.log("\nsetups");
let total = 0;
let count = 0;
let gated = 0; // the same total, keeping only setups the reward-to-risk gate would let through
let gatedCount = 0;
for (const { verdict: { setup: s } } of rows) {
  if (!s) continue;
  const o = outcomeOf(s, entry.filter((c) => c.t > s.barT));
  if (o.r !== null) (total += o.r), count++;
  if (o.r !== null && s.rr >= 1.5) (gated += o.r), gatedCount++;
  console.log(time(s.barT), s.type, s.grade, s.direction, "entry", s.entry, "stop", s.stop, "t1", s.target1, "t2", s.target2, "rr", s.rr, "->", o.result, o.r?.toFixed(2) ?? "");
}
const sideways = rows.filter((r) => r.verdict.trend15 === "sideways").length;
console.log(`\n${rows.length} candles, 15m sideways on ${sideways}; ${count} closed setups, total ${total.toFixed(2)}R before costs`);
console.log(`with reward to risk of 1.5 or more: ${gatedCount} closed setups, total ${gated.toFixed(2)}R before costs`);

console.log("\nblocks on the last day of 3m candles");
for (const blk of rows.at(-1)?.verdict.blocks ?? []) {
  if (blk.originT >= Date.parse(`${from}T15:00:00+05:30`) && blk.originT < Date.parse(`${from}T18:00:00+05:30`))
    console.log(time(blk.originT), blk.side, blk.low, blk.high, "->", blk.end ? `${blk.end.how} ${time(blk.end.t)}` : "live");
}

const save = opt("save", "");
if (save) writeFileSync(save, JSON.stringify({ entry, structure }));
