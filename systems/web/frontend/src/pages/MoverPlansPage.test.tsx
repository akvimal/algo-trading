import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MoverPlansPage } from "./MoverPlansPage";

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
const plan = (id: number, symbol: string, status: string, over: object = {}) => ({
  id, symbol, status, analysed_on: "2026-12-23", day_change_pct: 4, close: 100, entry_lo: 99, entry_hi: 101, entry: 100, stop: 95, target1: 110, target2: 120,
  reward_risk: 2, status_reason: null, expires_on: "2027-01-10", quantity: null, entry_price: null, half_exit_price: null, exit_price: null, pnl: null,
  fundamentals: null, events: [], ...over,
});

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date("2026-12-28T06:00:00Z"));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.includes("/quotes/ltp/batch")) return json({ prices: { FAR: 110, NEAR: 99.5, HELD: 130 } });
      return json([plan(1, "NOPRICE", "waiting", { reward_risk: null }), plan(2, "FAR", "waiting"), plan(3, "NEAR", "waiting"), plan(4, "HELD", "open", { entry_price: 100 })]);
    }),
  );
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Mover plans", () => {
  it("lists bought plans first, then waiting plans nearest their entry, with distance, reward to risk and age", async () => {
    render(<MoverPlansPage />);
    await screen.findByText(/-0\.5% from entry/);
    const cards = screen.getAllByRole("button", { expanded: false });
    expect(cards.map((c) => c.querySelector("strong")?.textContent)).toEqual(["HELD", "NEAR", "FAR", "NOPRICE"]);
    expect(cards[1]).toHaveTextContent("reward to risk 2 · 5 days old · now 99.5 (-0.5% from entry)");
    expect(cards[3]).not.toHaveTextContent("reward to risk");
  });
});
