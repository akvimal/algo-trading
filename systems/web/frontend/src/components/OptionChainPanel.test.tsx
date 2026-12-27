import { render, screen } from "@testing-library/react";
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
