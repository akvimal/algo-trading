import { describe, expect, it } from "vitest";
import { suggestLevel, type SuggestZone } from "./levelSuggestion";

const demand = (proximal: number, distal: number, mitigated = false): SuggestZone => ({ tf: "15m", kind: "demand", proximal, distal, mitigated });
const supply = (proximal: number, distal: number, mitigated = false): SuggestZone => ({ tf: "15m", kind: "supply", proximal, distal, mitigated });
const base = { price: 1000, typicalMove: 10, minRR: 2 };

describe("suggestLevel stop", () => {
  it("goes just past the nearest demand zone below a buy", () => {
    const s = suggestLevel({ ...base, field: "stop", action: "BUY", zones: [demand(970, 960), demand(990, 985), supply(995, 999)] });
    expect(s?.price).toBe(982.5);
    expect(s?.why).toContain("below the 15m demand zone");
  });

  it("goes just above the nearest supply zone for a sell", () => {
    expect(suggestLevel({ ...base, field: "stop", action: "SELL", zones: [supply(1010, 1015)] })?.price).toBe(1017.5);
  });

  it("skips a zone that was already tested, one inside the noise and one too far", () => {
    for (const z of [demand(990, 985, true), demand(999, 998), demand(920, 900)]) {
      expect(suggestLevel({ ...base, field: "stop", action: "BUY", zones: [z] })?.price).toBe(990);
    }
  });

  it("measures from the waiting order's entry, not the live price", () => {
    expect(suggestLevel({ ...base, field: "stop", action: "BUY", entry: 950 })?.price).toBe(940);
  });
});

describe("suggestLevel target", () => {
  it("stops just short of the supply zone when that pays enough", () => {
    const s = suggestLevel({ ...base, field: "target", action: "BUY", stop: 990, zones: [supply(1040, 1050)] });
    expect(s?.price).toBe(1037.5);
    expect(s?.why).toContain("Just short of");
  });

  it("keeps the minimum reward-to-risk and says which zone is in the way", () => {
    const s = suggestLevel({ ...base, field: "target", action: "BUY", stop: 990, zones: [supply(1012, 1018)] });
    expect(s?.price).toBe(1020);
    expect(s?.why).toContain("in the way");
  });

  it("measures the risk from the stop on the ticket", () => {
    expect(suggestLevel({ ...base, field: "target", action: "BUY", stop: 950 })?.price).toBe(1100);
    expect(suggestLevel({ ...base, field: "target", action: "SELL", stop: 1030, minRR: 3 })?.price).toBe(910);
  });

  it("ignores a stop left on the wrong side", () => {
    expect(suggestLevel({ ...base, field: "target", action: "BUY", stop: 1050 })?.price).toBe(1020);
  });
});

it("has nothing to suggest without a price", () => {
  expect(suggestLevel({ field: "stop", action: "BUY", price: null })).toBeNull();
});
