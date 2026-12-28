import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { OptionGroup, Position } from "../api/types";
import { PositionStrip } from "./PositionStrip";

const position = (over: Partial<Position> = {}) =>
  ({ id: "p1", symbol: "SBIN", action: "BUY", status: "OPEN", quantity: 100, entry_price: 800, live_price: 810, unrealized_pnl: 1000, option_group_id: null, ...over }) as Position;
const group = { id: "g1", underlying_symbol: "NIFTY", strategy_type: "bull_call_spread", action: "BUY", status: "OPEN", quantity: 65, net_debit: 40, live_combined_price: 30, unrealized_pnl: -650 } as OptionGroup;

const stub = (status = 200, body: unknown = {}) => {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method} ${url}`);
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  }));
  return calls;
};

afterEach(() => vi.unstubAllGlobals());

describe("PositionStrip", () => {
  it("is absent with nothing open, and never lists an option leg on its own", () => {
    const { container } = render(<PositionStrip positions={[position({ status: "CLOSED" }), position({ id: "leg", option_group_id: "g1" })]} groups={[]} onChanged={() => {}} />);
    expect(container.innerHTML).toBe("");
  });

  it("lists positions and spreads with their total", () => {
    render(<PositionStrip positions={[position()]} groups={[group]} onChanged={() => {}} />);
    const text = screen.getByTestId("position-strip").textContent;
    expect(text).toContain("Open (2)");
    expect(text).toContain("NIFTY bull call spread");
    expect(text).toContain("350");
  });

  it("closes a paper trade on one click and cannot be clicked twice", async () => {
    const calls = stub();
    const onChanged = vi.fn();
    render(<PositionStrip positions={[position()]} groups={[group]} onChanged={onChanged} />);
    const button = screen.getByRole("button", { name: "Exit SBIN" });
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(calls).toHaveLength(1);
    expect(calls[0]).toContain("/positions/p1/square-off");
    fireEvent.click(screen.getByRole("button", { name: "Exit NIFTY bull call spread" }));
    await waitFor(() => expect(calls[1]).toContain("/option-groups/g1/square-off"));
  });

  it("asks again before closing a live position", async () => {
    const calls = stub();
    render(<PositionStrip positions={[position({ is_live_broker_order: true })]} groups={[]} onChanged={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Exit SBIN" }));
    expect(calls).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Confirm exit SBIN" }));
    await waitFor(() => expect(calls).toHaveLength(1));
  });

  it("shows why an exit failed and lets it be tried again", async () => {
    stub(422, { detail: "market is closed" });
    render(<PositionStrip positions={[position()]} groups={[]} onChanged={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Exit SBIN" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("market is closed"));
    expect((screen.getByRole("button", { name: "Exit SBIN" }) as HTMLButtonElement).disabled).toBe(false);
  });
});
