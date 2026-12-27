import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OptionCosts } from "./OptionCosts";

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
const leg = (action: string, strike: number, premium: number | null) => ({ action, strike, premium, option_type: "CE", expiry: "2026-12-29", security_id: String(strike) });
const stub = (legs: unknown[]) => {
  const calls: { url: string; body: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, body: String(init?.body ?? "") });
    if (url.includes("preview-legs")) return json({ strategy_type: "x", expiry: "2026-12-29", legs });
    if (url.includes("lot-size")) return json({ lot_size: 65 });
    if (url.includes("order-charges")) return json({ total: 30 });
    return json({ raw: { totalMargin: 40000 } });
  }));
  return calls;
};
const show = (style: "naked" | "spread", lots: number | null = 2) =>
  render(<OptionCosts segment="NSE" symbol="NIFTY" side="BUY" style={style} moneyness="ATM" spreadWidth={2} expiry={null} primaryStrike={null} secondStrike={null} lots={lots} price={25300} holdOvernight={false} />);
const text = () => screen.getByTestId("option-costs").textContent ?? "";

afterEach(() => vi.unstubAllGlobals());

describe("OptionCosts", () => {
  it("shows the premium, the loss it is capped at and charges for a bought option, with no margin call", async () => {
    const calls = stub([leg("BUY", 25300, 100)]);
    show("naked");
    await waitFor(() => expect(text()).toContain("Premium paid ₹13,000"), { timeout: 3000 });
    expect(text()).toContain("Quantity 130");
    expect(text()).toContain("Max loss ₹13,000");
    expect(text()).not.toContain("Max profit");
    expect(text()).toContain("Charges about ₹30");
    expect(calls.some((c) => c.url.includes("margin"))).toBe(false);
  });

  it("shows both caps and Dhan's margin for a spread", async () => {
    const calls = stub([leg("BUY", 25300, 100), leg("SELL", 25400, 60)]);
    show("spread");
    await waitFor(() => expect(text()).toContain("Margin (Dhan) ₹40,000"), { timeout: 3000 });
    expect(text()).toContain("Max loss ₹5,200");
    expect(text()).toContain("Max profit ₹7,800");
    expect(text()).toContain("Charges about ₹60");
    expect(calls.find((c) => c.url.includes("margin/combo"))?.body).toContain('"transaction_type":"SELL"');
    expect(calls[0].url).toContain("spread_width=2");
  });

  it("gives figures for one lot when the server sizes the order", async () => {
    stub([leg("BUY", 25300, 100)]);
    show("naked", null);
    await waitFor(() => expect(text()).toContain("For 1 lot"), { timeout: 3000 });
    expect(text()).toContain("quantity 65");
  });

  it("says so when there is no premium", async () => {
    stub([leg("BUY", 25300, null)]);
    show("naked");
    await waitFor(() => expect(text()).toContain("Cost not available"), { timeout: 3000 });
  });
});
