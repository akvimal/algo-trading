import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { OptionChain } from "../api/types";
import { OptionChainPanel, nearStrikes } from "./OptionChainPanel";

afterEach(() => vi.unstubAllGlobals());

const strikes = Array.from({ length: 41 }, (_, i) => ({ strike: 24000 + i * 50 }));
const chain = (spot: number) => ({ underlying_symbol: "NIFTY", underlying_exchange: "NSE", expiry: "2026-12-29", underlying_last_price: spot, strikes }) as OptionChain;

describe("option chain", () => {
  it("keeps eight strikes either side of the price and marks the nearest", () => {
    const near = nearStrikes(chain(25012));
    expect(near.atm).toBe(25000);
    expect([near.rows.length, near.rows[0].strike, near.rows[16].strike]).toEqual([17, 24600, 25400]);
    expect(nearStrikes(chain(10)).rows).toHaveLength(9); // at the edge there is nothing below
  });

  it("asks for nothing until it is opened", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    render(<OptionChainPanel exchange="NSE" symbol="NIFTY" />);
    expect(screen.getByText("Option chain")).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe("picking from the option chain", () => {
  const leg = (last_price: number) => ({ security_id: "1", last_price, oi: 100000, moneyness: "ATM" });
  const serve = () =>
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      new Response(JSON.stringify(url.includes("expiries") ? { expiries: ["2026-12-29"] } : { ...chain(25000), strikes: [{ strike: 25000, ce: leg(120), pe: leg(95) }] }), { status: 200, headers: { "content-type": "application/json" } }),
    ));
  const open = () => {
    const details = screen.getByText("Option chain").closest("details") as HTMLDetailsElement;
    details.open = true;
    fireEvent(details, new Event("toggle"));
  };

  it("hands the tapped call or put to the ticket with its expiry", async () => {
    serve();
    const onPick = vi.fn();
    render(<OptionChainPanel exchange="NSE" symbol="NIFTY" onPick={onPick} />);
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Buy 25000 PE" }));
    expect(onPick).toHaveBeenCalledWith({ optionType: "PE", strike: 25000, expiry: "2026-12-29" });
  });

  it("is read-only with nowhere to put a pick", async () => {
    serve();
    render(<OptionChainPanel exchange="NSE" symbol="NIFTY" />);
    open();
    expect((await screen.findByRole("table")).textContent).toContain("120");
    expect(screen.queryByRole("button", { name: /Buy 25000/ })).toBeNull();
  });
});
