import { describe, expect, it } from "vitest";
import { findBlocks } from "./blocks";
import fixture from "./fixtures/btcusd-2026-12-16.json";
import { outcomeOf, replay } from "./replay";
import { evaluate, type Inputs, type Setup } from "./setups";
import { findSwings, trendOf } from "./structure";
import { DEFAULT_CONFIG as cfg, type Candle } from "./types";

const M3 = 180_000;
/** Candles from [open, high, low, close] rows, three minutes apart. */
const bars = (rows: number[][]): Candle[] => rows.map(([open, high, low, close], i) => ({ t: i * M3, open, high, low, close }));
const flat = (n: number, price = 100) => bars(Array.from({ length: n }, () => [price, price + 1, price - 1, price]));
/** A zigzag through the given closes, five candles per leg. */
function path(points: number[]): Candle[] {
  const rows: number[][] = [];
  for (let p = 1; p < points.length; p++) {
    for (let k = 1; k <= 5; k++) {
      const open = points[p - 1] + ((points[p] - points[p - 1]) * (k - 1)) / 5;
      const close = points[p - 1] + ((points[p] - points[p - 1]) * k) / 5;
      const wick = k === 5 ? 1 : 0.5; // the turning candle reaches furthest, so it is a swing
      rows.push([open, Math.max(open, close) + wick, Math.min(open, close) - wick, close]);
    }
  }
  return bars(rows);
}
const DOWN = [110, 90, 120, 105, 125, 90, 100, 70, 82]; // a higher low at 105, broken on the way down

describe("swings and structure", () => {
  it("knows a swing only after two candles to its right close", () => {
    const c = bars([[1, 2, 1, 2], [2, 3, 2, 3], [3, 9, 3, 4], [4, 5, 2, 3], [3, 4, 2, 2]]);
    expect(findSwings(c.slice(0, 4), 2)).toEqual([]);
    expect(findSwings(c, 2)).toEqual([{ i: 2, kind: "high", price: 9, knownAt: 4 }]);
  });

  it("turns down on a close below a higher low, up on a close above a lower high", () => {
    // Higher low at 105 (above 90), then broken.
    expect(trendOf(path([110, 90, 120, 105, 125, 95]), cfg)).toBe("down");
    // Lower high at 110, then broken.
    expect(trendOf(path([130, 100, 120, 90, 110, 95, 118]), cfg)).toBe("up");
  });

  it("keeps its direction through quiet candles, and is sideways only before the first break", () => {
    const c = path([110, 90, 120, 105, 125, 95]);
    const quiet = flat(25, 95).map((x, i) => ({ ...x, t: c.length * M3 + i * M3 }));
    expect(trendOf([...c, ...quiet], cfg)).toBe("down");
    expect(trendOf(flat(30), cfg)).toBe("sideways");
  });
});

describe("order blocks", () => {
  // Flat candles with a swing high at 105, a small down candle, then a large up candle closing above it.
  const base = [...Array(20).fill([100, 101, 99, 100.5]), [100, 105, 99, 100], [100, 101, 99, 100.5], [100, 101, 99, 100.5], [101, 102, 99, 100]];
  const impulse = [100, 111, 100, 110];
  const of = (...after: number[][]) => findBlocks(bars([...base, impulse, ...after]), cfg);

  it("takes the candle before the imbalance candle", () => {
    expect(of()).toEqual([{ side: "bullish", low: 99, high: 102, originT: 23 * M3, imbalanceT: 24 * M3, end: null }]);
  });

  it("gives one retest, which may span several candles", () => {
    expect(of([103, 104, 101, 101.5], [101.5, 104, 101, 103])[0].end).toEqual({ how: "rejected", t: 26 * M3 });
    expect(of([103, 104, 101, 101.5], [104, 106, 103, 105])[0].end?.how).toBe("left");
  });

  it("is cancelled by a close beyond the far edge and expires after 20 candles", () => {
    expect(of([103, 104, 97, 98])[0].end?.how).toBe("cancelled");
    expect(of(...Array(21).fill([110, 111, 109, 110]))[0].end?.how).toBe("expired");
  });
});

describe("setups", () => {
  const c = path(DOWN);
  const judge = (bar: number[], extra: Partial<Inputs> = {}) => {
    const [open, high, low, close] = bar;
    const entry = [...c, { t: c.length * M3, open, high, low, close }];
    return evaluate({ symbol: "BTCUSD", entry, structure: c, zones: [], levels: [{ kind: "resistance", price: 80 }], oi: null, ...extra }, cfg);
  };
  const rejection = [75, 81, 73, 74];

  it("is grade B without OI and grade A when call OI grows faster", () => {
    expect(judge(rejection).setup).toMatchObject({ type: "standard", grade: "B", direction: "short", entry: 74, stop: 81 });
    expect(judge(rejection, { oi: { callPct: 3, putPct: 1 } }).setup?.grade).toBe("A");
    expect(judge(rejection, { oi: { callPct: 1, putPct: 3 } }).setup?.grade).toBe("B");
  });

  it("needs a rejection at a level on the trade's side", () => {
    expect(judge(rejection, { levels: [] }).setup).toBeNull();
    expect(judge(rejection, { levels: [{ kind: "support", price: 80 }] }).setup).toBeNull();
    expect(judge([75, 81, 74, 80.5]).setup).toBeNull();
  });
});

describe("outcome", () => {
  const s = { direction: "short", entry: 100, stop: 110, target1: 90, target2: 70 } as Setup;
  it("books half at Target 1 and moves the stop to entry", () => {
    expect(outcomeOf(s, bars([[100, 101, 89, 90], [90, 100, 90, 99]]))).toEqual({ result: "target1+breakeven", r: 0.5 });
    expect(outcomeOf(s, bars([[100, 101, 89, 90], [90, 91, 69, 70]]))).toEqual({ result: "target1+2", r: 2 });
    expect(outcomeOf({ ...s, target2: null }, bars([[100, 101, 89, 90]]))).toEqual({ result: "target1", r: 1 });
    expect(outcomeOf(s, bars([[100, 111, 89, 90]]))).toEqual({ result: "stop", r: -1 });
  });
});

describe("16 December, stored BTCUSD candles", () => {
  const { entry, structure } = fixture;
  const ist = (s: string) => Date.parse(`2026-12-16T${s}:00+05:30`);
  const day = replay("BTCUSD", entry, structure, cfg, ist("00:00"));
  const at = (s: string) => day.find((r) => r.bar.t === ist(s))!.verdict;

  it("judges a candle the same whether or not later candles exist", () => {
    const upTo = (s: string) => entry.filter((x) => x.t <= ist(s));
    const short = replay("BTCUSD", upTo("14:30"), structure, cfg, ist("14:30"));
    expect(short[0].verdict.setup).toEqual(at("14:30").setup);
    expect(at("14:30").setup).not.toBeNull();
  });

  // The spec's three cases, as the rules actually read the stored candles. Awaiting confirmation.
  it("finds no standard short at 15:24: the candle touched no zone (option-chain levels have no history)", () => {
    expect(at("15:24")).toMatchObject({ trend15: "down", trend3: "down", setup: null, reason: "not at a zone or level" });
  });

  it("finds neither of the spec's blocks: both imbalance candles are under 1.5 times the average body", () => {
    const blocks = findBlocks(entry.filter((x) => x.t <= ist("17:15")), cfg);
    expect(blocks.filter((b) => b.originT === ist("16:51") || b.originT === ist("17:09"))).toEqual([]);
  });

  it("reads 15m as down at 17:06", () => {
    expect(at("17:06").trend15).toBe("down");
  });
});
