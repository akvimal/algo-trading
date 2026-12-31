import { afterEach, describe, expect, it } from "vitest";
import type { OiRow } from "../api/types";
import { loadPresets, matchingPreset, oiCsv, storePresets, withPreset } from "./scanExtras";
import { OI_DEFAULTS } from "./scanModel";

afterEach(() => localStorage.clear());

describe("filter presets", () => {
  it("saves, reloads and recognises the preset on screen", () => {
    const filters = { ...OI_DEFAULTS, search: "REL" };
    storePresets("k", withPreset([], { name: "Mine", filters, trade: "any" }));
    const back = loadPresets("k", OI_DEFAULTS);
    expect(matchingPreset(back, filters, "any")?.name).toBe("Mine");
    expect(matchingPreset(back, OI_DEFAULTS, "any")).toBeUndefined();
  });

  it("replaces a preset of the same name", () => {
    const one = withPreset([], { name: "A", filters: OI_DEFAULTS, trade: "any" });
    const two = withPreset(one, { name: "A", filters: { ...OI_DEFAULTS, search: "X" }, trade: "any" });
    expect(two).toHaveLength(1);
    expect(two[0].filters.search).toBe("X");
  });

  it("fills in filters an old preset lacks, and ignores junk", () => {
    localStorage.setItem("k", JSON.stringify([{ name: "Old", filters: { search: "TCS" } }, { nope: 1 }]));
    expect(loadPresets("k", OI_DEFAULTS)).toEqual([{ name: "Old", filters: { ...OI_DEFAULTS, search: "TCS" }, trade: "any" }]);
    localStorage.setItem("k", "{not json");
    expect(loadPresets("k", OI_DEFAULTS)).toEqual([]);
  });
});

describe("oiCsv", () => {
  it("writes one line per stock, marking readings worked out from the price", () => {
    const row = { symbol: "TCS", spot_price: 100, price_change_pct: -1.5, total_call_oi: 10, total_put_oi: 20, call_oi_change_pct: 3, put_oi_change_pct: null, call_activity: "writing", put_activity: null, call_buildup: null, put_buildup: "long_buildup", pcr: 2 } as unknown as OiRow;
    const lines = oiCsv([row], {}, "2026-12-24").split("\r\n");
    expect(lines).toHaveLength(2);
    expect(lines[1]).toBe("TCS,2026-12-24,100,-1.5,10,20,3,,Writing,Writing (likely),2,,");
  });
});
