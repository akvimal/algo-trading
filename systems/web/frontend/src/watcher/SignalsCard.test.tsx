import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SignalsCard } from "./SignalsCard";

const calls: string[] = [];
let rows: unknown[] = [];

vi.mock("../api/http", async () => {
  const actual = await vi.importActual<typeof import("../api/http")>("../api/http");
  return { ...actual, api: async (_s: string, path: string) => (calls.push(path), rows) };
});

const trade = {
  id: 1, symbol: "NIFTY", rules_version: "nifty-ema-14-20-3m-v1", bar_at: "2026-12-23T09:39:00+05:30", direction: "short",
  entry: 25421.95, initial_stop: 25467.78, stop: 25467.78, status: "closed", status_reason: null,
  entry_premium: 122.9, exit_premium: 101.05, exit_reason: "spot_stop_loss", pnl: -4369.69,
};

beforeEach(() => {
  calls.length = 0;
  rows = [trade, { ...trade, id: 2, direction: "long", status: "skipped", status_reason: "a trade is already open", entry_premium: null, exit_premium: null, exit_reason: null, pnl: null }];
});

describe("SignalsCard", () => {
  it("lists each cross at its candle's close with the result or why it was skipped", async () => {
    render(<SignalsCard />);
    expect(await screen.findByText(/09:42 · EMA 14 crossed below EMA 20/)).toBeTruthy();
    expect(screen.getByText(/premium 122.9 → 101.05 · stop hit/)).toBeTruthy();
    expect(screen.getByText("a trade is already open")).toBeTruthy();
    expect(screen.getByText(/1 closed trade,/)).toBeTruthy();
  });

  it("asks for the earlier day, and cannot go past today", async () => {
    render(<SignalsCard />);
    expect((screen.getByLabelText("Next day") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Day"), { target: { value: "2026-12-22" } });
    await waitFor(() => expect(calls).toContain("/journal/ema?date=2026-12-22"));
    fireEvent.click(screen.getByLabelText("Previous day"));
    await waitFor(() => expect(calls).toContain("/journal/ema?date=2026-12-21"));
  });
});
