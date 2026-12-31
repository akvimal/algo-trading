// Decides what to do when time has moved on: which candles are new, which were missed, what to save
// and what to announce. Everything outside is passed in, so it runs in the worker and in tests.
// It has no way to place an order.
import { NO_OI, justRolled, type OiReading } from "./oi";
import { rsi } from "./rsi";
import { evaluate, type Setup } from "./setups";
import type { Candle, Config } from "./types";
import { chartZones } from "./zones";

export const SYMBOLS = ["BTCUSD", "ETHUSD"] as const;
export type Sym = (typeof SYMBOLS)[number];

const M3 = 180_000;
const M15 = 900_000;
const SETTLE = 8_000; // let the provider publish the closing candle
const LATE = 5 * 60_000; // no new candle for this long past its close: a data failure
const OI_LATE = 15 * 60_000;
const RETRY_AFTER = 5_000; // between attempts while a candle is not there yet
const MAX_BACKLOG = 480; // one day
const SHIFT_ALERT = 3;

export type Observation = { symbol: Sym; bar_at: string; outcome: "setup" | "watching" | "missed" | "data_failure"; reason: string; data: Record<string, unknown> };
export type Deps = {
  candles(symbol: Sym, interval: "3min" | "15min", days: number): Promise<Candle[]>;
  oi(symbol: Sym, now: number): Promise<OiReading>;
  lastBars(): Promise<Record<Sym, string | null>>;
  saveObservations(rows: Observation[]): Promise<unknown>;
  /** `new` is false when the server already had this setup. */
  saveSetup(body: { setup_id: string; symbol: Sym; bar_at: string; data: Record<string, unknown>; text: string }): Promise<{ new: boolean }>;
  saveBlocks(rows: { symbol: Sym; origin_at: string; side: string; data: Record<string, unknown> }[]): Promise<unknown>;
  /** Telegram, once per key. */
  alert(key: string, text: string): Promise<unknown>;
  notify(text: string): void;
  processed(symbol: Sym, barT: number): void;
  failed(message: string | null): void;
};

const iso = (t: number) => new Date(t).toISOString();
const latestClosed = (now: number) => Math.floor((now - SETTLE) / M3) * M3 - M3;

function describe(symbol: Sym, s: Setup): string {
  return `${symbol} grade ${s.grade} ${s.direction} (${s.type === "standard" ? "standard" : "block retest"}). Entry ${s.entry}, stop ${s.stop}, target ${s.target1}${s.target2 === null ? "" : ` then ${s.target2}`}, ${s.rr}R. No order placed.`;
}

export class Engine {
  private busy = false;
  private done: Partial<Record<Sym, number>> = {};
  private tried: Partial<Record<Sym, number>> = {};
  private loaded = false;
  private blocks = new Map<string, string>();
  private side: Partial<Record<Sym, number>> = {};
  private badSince: Record<string, number> = {};

  constructor(private deps: Deps, private cfg: Config) {}

  async tick(now: number): Promise<void> {
    if (this.busy) return;
    const latest = latestClosed(now);
    if (this.loaded && SYMBOLS.every((s) => (this.done[s] ?? 0) >= latest)) return;
    this.busy = true;
    try {
      if (!this.loaded) {
        const seen = await this.deps.lastBars();
        for (const s of SYMBOLS) if (seen[s]) this.done[s] = Date.parse(seen[s]!);
        this.loaded = true;
      }
      let failure: string | null = null;
      for (const symbol of SYMBOLS) {
        try {
          await this.run(symbol, now, latest);
        } catch (e) {
          failure = `${symbol}: ${e instanceof Error ? e.message : String(e)}`;
        }
        // Behind by more than a candle and a half for too long: say so once per episode.
        const behind = (this.done[symbol] ?? 0) < latest;
        await this.watch(`data:${symbol}`, behind, now, LATE - M3, `no new ${symbol} candle is being processed.`);
      }
      this.deps.failed(failure);
    } catch (e) {
      this.deps.failed(e instanceof Error ? e.message : String(e));
    } finally {
      this.busy = false;
    }
  }

  private async watch(key: string, bad: boolean, now: number, after: number, text: string) {
    if (!bad) {
      delete this.badSince[key];
      return;
    }
    const since = (this.badSince[key] ??= now);
    if (now - since < after) return;
    this.deps.notify(text);
    this.badSince[key] = Number.MAX_SAFE_INTEGER - after; // quiet until it has recovered
    await this.deps.alert(`${key}:${since}`, text).catch(() => {});
  }

  private async run(symbol: Sym, now: number, latest: number) {
    const done = this.done[symbol] ?? latest - M3;
    if (done >= latest || now - (this.tried[symbol] ?? 0) < RETRY_AFTER) return;
    this.tried[symbol] = now;
    const [three, fifteen] = [await this.deps.candles(symbol, "3min", 2), await this.deps.candles(symbol, "15min", 7)];
    const entry = three.filter((c) => c.t + M3 <= now);
    if (!entry.length || entry[entry.length - 1].t <= done) return; // not published yet: try again on the next tick

    const rows: Observation[] = [];
    let reached = done;
    let live: { setup: Setup; bar: Candle } | null = null;
    let blocks: ReturnType<typeof evaluate>["blocks"] = [];
    for (let t = Math.max(done + M3, latest - (MAX_BACKLOG - 1) * M3); t <= latest; t += M3) {
      const i = entry.findIndex((c) => c.t === t);
      if (i < 0) {
        if (t === latest) break; // the newest may still arrive
        rows.push({ symbol, bar_at: iso(t), outcome: "data_failure", reason: "candle missing from the price history", data: {} });
        reached = t;
        continue;
      }
      const bar = entry[i];
      const current = t === latest;
      const reading = current ? await this.deps.oi(symbol, now).catch(() => NO_OI("option data could not be read")) : NO_OI("not watched live");
      const structure = fifteen.filter((c) => c.t + M15 <= t + M3).slice(-672);
      const window = entry.slice(Math.max(0, i - 479), i + 1);
      const zones = chartZones(structure);
      const v = evaluate({ symbol, entry: window, structure, zones, levels: reading.levels, oi: reading.oi }, this.cfg);
      blocks = v.blocks;
      if (current && v.setup) live = { setup: v.setup, bar };
      rows.push({
        symbol,
        bar_at: iso(t),
        outcome: !current ? "missed" : v.setup ? "setup" : "watching",
        reason: !current ? "not watched live" : reading.why ? `${v.reason}; OI unavailable: ${reading.why}` : v.reason,
        data: {
          open: bar.open, high: bar.high, low: bar.low, close: bar.close, trend_15m: v.trend15, trend_3m: v.trend3, zones,
          levels: reading.levels, ...reading.log, rsi_3m: rsi(window.map((c) => c.close)), rsi_15m: rsi(structure.map((c) => c.close)),
        },
      });
      reached = t;
      if (current) {
        await this.watch(`oi:${symbol}`, reading.oi === null && !justRolled(now), now, OI_LATE, `${symbol} option OI has been unavailable for 15 minutes.`);
        await this.shift(symbol, t, reading.shift15);
      }
    }
    if (!rows.length) return;

    // Saved before `done` moves, so a failed save is tried again; every save ignores repeats.
    await this.deps.saveObservations(rows);
    if (live) {
      const { setup: s, bar } = live;
      const text = describe(symbol, s);
      const saved = await this.deps.saveSetup({
        setup_id: s.id, symbol, bar_at: iso(bar.t), text,
        data: { type: s.type, grade: s.grade, direction: s.direction, passed: s.passed, entry: s.entry, stop: s.stop, target1: s.target1, target2: s.target2, rr: s.rr },
      });
      if (saved.new) this.deps.notify(text);
    }
    const changed = blocks.filter((b) => this.blocks.get(`${symbol}:${b.originT}:${b.side}`) !== (b.end?.how ?? "live"));
    if (changed.length) {
      await this.deps.saveBlocks(changed.map((b) => ({
        symbol, origin_at: iso(b.originT), side: b.side,
        data: { low: b.low, high: b.high, imbalance_at: iso(b.imbalanceT), ended: b.end?.how ?? null, ended_at: b.end ? iso(b.end.t) : null },
      })));
      for (const b of changed) this.blocks.set(`${symbol}:${b.originT}:${b.side}`, b.end?.how ?? "live");
    }
    this.done[symbol] = reached;
    this.deps.processed(symbol, reached);
  }

  /** An OI shift beyond the threshold on the other side from the last one beyond it. */
  private async shift(symbol: Sym, barT: number, shift: number | null) {
    if (shift === null || Math.abs(shift) <= SHIFT_ALERT) return;
    const side = Math.sign(shift);
    const before = this.side[symbol];
    this.side[symbol] = side;
    if (before === undefined || before === side) return;
    const text = `${symbol} 15m OI shift flipped to ${side > 0 ? "bullish" : "bearish"} (${shift.toFixed(1)}).`;
    this.deps.notify(text);
    await this.deps.alert(`shift:${symbol}:${barT}`, text).catch(() => {});
  }
}
