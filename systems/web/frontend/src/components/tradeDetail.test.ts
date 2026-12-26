import { describe, expect, it } from "vitest";
import type { OptionGroup, Position } from "../api/types";
import { contractName, groupDetail, heldFor, positionDetail } from "./tradeDetail";

const leg = (symbol: string, action: "BUY" | "SELL", entry_price: number, exit_price: number) => ({ id: symbol, symbol, action, quantity: 75, entry_price, exit_price, pnl: 0, status: "CLOSED" });
const group = (o: Partial<OptionGroup>) =>
  ({ underlying_symbol: "NIFTY", quantity: 75, net_debit: 100, combined_stop_loss_price: null, pnl: 1500, entry_time: "2026-12-23T04:00:00Z", exit_time: "2026-12-23T04:18:00Z", legs: [], ...o }) as OptionGroup;
const position = (o: Partial<Position>) =>
  ({ symbol: "RELIANCE", quantity: 10, entry_price: 100, exit_price: 112, stop_loss_price: 108, pnl: 120, entry_time: "2026-12-23T04:00:00Z", exit_time: "2026-12-23T05:04:00Z", ...o }) as Position;

describe("contract name", () => {
  it("reads as strike and expiry", () => {
    expect(contractName(["NIFTY-29Dec2026-25300-CE"], "NIFTY")).toBe("NIFTY 29 Dec 25300 CE");
    expect(contractName(["NIFTY-29Dec2026-25300-CE", "NIFTY-29Dec2026-25400-CE"], "NIFTY")).toBe("NIFTY 29 Dec 25300/25400 CE");
    expect(contractName(["GOLDM-05Jan2027-FUT"], "GOLDM")).toBe("GOLDM 05 Jan FUT");
    expect(contractName(["RELIANCE"], "RELIANCE")).toBe("RELIANCE");
    expect(contractName([], "NIFTY")).toBe("NIFTY");
  });
});

describe("trade detail", () => {
  it("takes R from the stop the trade started with, not one trailed since", () => {
    expect(positionDetail(position({ initial_stop_loss_price: 96 })).r).toBe(3);
    expect(positionDetail(position({})).r).toBeNull(); // only a later stop: not what was risked at entry
  });
  it("nets the two legs of a spread into one entry and exit", () => {
    const g = group({ combined_stop_loss_price: 80, legs: [leg("NIFTY-29Dec2026-25300-CE", "BUY", 150, 170), leg("NIFTY-29Dec2026-25400-CE", "SELL", 50, 50)] });
    expect(groupDetail(g)).toMatchObject({ qty: 75, entry: 100, exit: 120, held: "18m", r: 1 });
  });
  it("shows no R when an option's risk in rupees was never set", () => {
    expect(groupDetail(group({})).r).toBeNull();
    expect(groupDetail(group({})).entry).toBeNull();
  });
  it("says how long it was held", () => {
    expect(heldFor("2026-12-23T04:00:00Z", "2026-12-23T05:04:00Z")).toBe("1h 04m");
    expect(heldFor("2026-12-20T04:00:00Z", "2026-12-23T06:00:00Z")).toBe("3d 2h");
    expect(heldFor(undefined, null)).toBeNull();
  });
});
