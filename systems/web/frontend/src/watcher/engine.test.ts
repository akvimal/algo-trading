import { describe, expect, it, vi } from "vitest";
import { Engine, type Deps, type Observation } from "./engine";
import fixture from "./fixtures/btcusd-2026-12-16.json";
import { NO_OI, justRolled, nearestExpiry, readOi } from "./oi";
import { rsi } from "./rsi";
import { DEFAULT_CONFIG } from "./types";

const M3 = 180_000;
const ist = (s: string) => Date.parse(`2026-12-16T${s}:00+05:30`);
/** Ten seconds after the candle starting at `s` closed. */
const after = (s: string) => ist(s) + M3 + 10_000;

function rig(lastBar: string | null = null) {
  const rows: Observation[] = [];
  const deps = {
    candles: vi.fn(async (_s: string, interval: string) => (interval === "3min" ? fixture.entry : fixture.structure)),
    oi: vi.fn(async () => NO_OI("test")),
    lastBars: vi.fn(async () => ({ BTCUSD: lastBar, ETHUSD: lastBar })),
    saveObservations: vi.fn(async (r: Observation[]) => void rows.push(...r)),
    saveSetup: vi.fn(async () => ({ new: true })),
    saveBlocks: vi.fn(async () => {}),
    alert: vi.fn(async () => {}),
    notify: vi.fn(),
    processed: vi.fn(),
    failed: vi.fn(),
  } satisfies Deps;
  const btc = () => rows.filter((r) => r.symbol === "BTCUSD");
  return { deps, engine: new Engine(deps, DEFAULT_CONFIG), btc };
}

describe("engine", () => {
  it("does not judge a candle that is still open", async () => {
    const { engine, btc } = rig();
    await engine.tick(ist("14:30") + M3 - 1_000);
    expect(btc().map((r) => Date.parse(r.bar_at))).toEqual([ist("14:27")]);
  });

  it("judges each closed candle once and announces a setup", async () => {
    const { deps, engine, btc } = rig();
    await engine.tick(after("14:30"));
    await engine.tick(after("14:30") + 1_000);
    expect(btc()).toHaveLength(1);
    expect(btc()[0]).toMatchObject({ outcome: "setup" });
    expect(deps.saveSetup).toHaveBeenCalledWith(expect.objectContaining({ symbol: "BTCUSD" }));
    expect(deps.notify).toHaveBeenCalledWith(expect.stringContaining("No order placed"));
  });

  it("stays quiet about a setup the server already has", async () => {
    const { deps, engine } = rig();
    deps.saveSetup.mockResolvedValue({ new: false });
    await engine.tick(after("14:30"));
    expect(deps.notify).not.toHaveBeenCalled();
  });

  it("logs candles it slept through without judging them as setups", async () => {
    const { deps, engine, btc } = rig(new Date(ist("14:24")).toISOString());
    await engine.tick(after("14:39"));
    expect(btc().map((r) => r.outcome)).toEqual(["missed", "missed", "missed", "missed", "setup"]);
    // 14:30 was a setup, but it was missed: only the live 14:39 one is saved.
    expect(deps.saveSetup).toHaveBeenCalledTimes(2); // BTCUSD and ETHUSD share the fixture
  });

  it("tries again when saving fails", async () => {
    const { deps, engine, btc } = rig();
    deps.saveObservations.mockRejectedValueOnce(new Error("down")).mockRejectedValueOnce(new Error("down"));
    await engine.tick(after("14:30"));
    expect(deps.failed).toHaveBeenLastCalledWith("ETHUSD: down");
    await engine.tick(after("14:30") + 5_000);
    expect(btc()).toHaveLength(1);
  });

  it("reports missing data once", async () => {
    const { deps, engine } = rig();
    deps.candles.mockResolvedValue([]);
    for (let s = 0; s < 12 * 60; s += 30) await engine.tick(after("14:30") + s * 1000);
    expect(deps.alert).toHaveBeenCalledTimes(2); // one per instrument
  });
});

describe("option data", () => {
  const summary = {
    underlying_exchange: "CRYPTO", underlying_last_price: 100, total_call_oi: 110, total_put_oi: 101, pcr: 0.9, strikes: [],
    total_call_oi_change_15m: 10, total_put_oi_change_15m: 1, total_call_oi_change_5m: null, total_put_oi_change_5m: null,
  } as never;

  it("reads percentage changes", () => {
    const r = readOi(summary, ist("12:00"));
    expect(r.oi).toEqual({ callPct: 10, putPct: 1 });
    expect(r.shift15).toBeCloseTo(-4.27, 1);
  });

  it("is unavailable until two 15m bars after the 17:30 expiry", () => {
    expect([justRolled(ist("17:29")), justRolled(ist("17:30")), justRolled(ist("17:59")), justRolled(ist("18:00"))]).toEqual([false, true, true, false]);
    expect(readOi(summary, ist("17:45")).oi).toBeNull();
    expect(nearestExpiry(["2026-12-17", "2026-12-16"], ist("17:00"))).toBe("2026-12-16");
    expect(nearestExpiry(["2026-12-17", "2026-12-16"], ist("17:31"))).toBe("2026-12-17");
  });
});

it("computes RSI", () => {
  expect(rsi(Array.from({ length: 20 }, (_, i) => i))).toBe(100);
  expect(rsi([1, 2])).toBeNull();
});
