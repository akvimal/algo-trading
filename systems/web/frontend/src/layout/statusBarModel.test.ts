import { describe, expect, it } from "vitest";
import type { Account, OptionGroup, Position } from "../api/types";
import { dayChangePct, lossUsed, openRisk, previousClose, sessionLeft, tokenState } from "./statusBarModel";

const NOW = new Date("2026-12-28T06:30:00Z"); // Monday 12:00 IST
const pos = (o: Partial<Position>) =>
  ({ id: "p", segment: "NSE", action: "BUY", status: "OPEN", quantity: 10, entry_price: 100, stop_loss_price: 95, option_group_id: null, pnl: null, exit_time: null, horizon: "intraday", ...o }) as Position;
const group = (o: Partial<OptionGroup>) => ({ id: "g", segment: "NSE", status: "OPEN", quantity: 75, net_debit: 100, combined_stop_loss_price: null, legs: [], ...o }) as OptionGroup;
const account = (o: Partial<Account>) => ({ segment: "NSE", max_daily_loss: 1000, ...o }) as Account;
const bar = (day: string, close: number) => ({ timestamp: `${day}T00:00:00`, close });

describe("open risk", () => {
  it("is the distance to the stop, never negative once the stop has passed the entry", () => {
    expect(openRisk([pos({}), pos({ action: "SELL", stop_loss_price: 104 }), pos({ stop_loss_price: 101 })], [])).toEqual({ amount: 90, unpriced: 0 });
  });
  it("counts what it cannot price instead of leaving it out silently", () => {
    expect(openRisk([pos({ stop_loss_price: null })], [group({})])).toEqual({ amount: 0, unpriced: 2 });
    expect(openRisk([], [group({ combined_stop_loss_price: 80 })])).toEqual({ amount: 1500, unpriced: 0 });
  });
  it("converts a dollar trade at its rate, and ignores closed trades and option legs", () => {
    expect(openRisk([pos({ currency: "USD", fx: 90 }), pos({ status: "CLOSED" }), pos({ option_group_id: "g" })], [])).toEqual({ amount: 4500, unpriced: 0 });
  });
});

describe("daily loss used", () => {
  const closed = (o: Partial<Position>) => pos({ status: "CLOSED", pnl: -400, exit_time: "2026-12-28T05:00:00Z", ...o });
  it("is today's booked loss against the limit, as the server's cap counts it", () => {
    const rows = [closed({}), closed({ option_group_id: "g" }), closed({ horizon: "positional" }), closed({ source: "agent" }), closed({ exit_time: "2026-12-24T05:00:00Z" })];
    expect(lossUsed([account({})], rows, NOW)).toEqual({ segment: "NSE", fraction: 0.8 });
  });
  it("shows the market closest to its limit, and nothing when no limit is set", () => {
    const rows = [closed({}), closed({ segment: "MCX", pnl: -900 })];
    expect(lossUsed([account({}), account({ segment: "MCX" })], rows, NOW)?.segment).toBe("MCX");
    expect(lossUsed([account({ max_daily_loss: null })], rows, NOW)).toBeNull();
  });
});

describe("index change", () => {
  it("compares with the last completed day while today is trading", () => {
    expect(previousClose([bar("2026-12-23", 90), bar("2026-12-24", 100), bar("2026-12-28", 101)], 102, NOW)).toBe(100);
    expect(dayChangePct(102, 100)).toBeCloseTo(2);
  });
  it("looks one day further back when the price shown is still the last session's close", () => {
    expect(previousClose([bar("2026-12-23", 90), bar("2026-12-24", 100)], 100, NOW)).toBe(90);
    expect(previousClose([], 100, NOW)).toBeNull();
    expect(dayChangePct(100, null)).toBeNull();
  });
});

describe("session and token", () => {
  it("says how long the NSE session has left", () => {
    expect(sessionLeft(NOW)).toBe("3h 30m");
    expect(sessionLeft(new Date("2026-12-27T06:30:00Z"))).toBeNull();
  });
  it("warns before the token expires and when it has", () => {
    expect(tokenState("2026-12-28T16:30:00Z", NOW)).toEqual({ label: "token 10h", tone: "ok" });
    expect(tokenState("2026-12-28T07:30:00Z", NOW)).toEqual({ label: "token 1h", tone: "warn" });
    expect(tokenState("2026-12-28T06:00:00Z", NOW)).toEqual({ label: "token expired", tone: "bad" });
    expect(tokenState(null, NOW)).toBeNull();
  });
});
