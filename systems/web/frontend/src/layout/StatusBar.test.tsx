import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StatusBar } from "./StatusBar";

// The shared setup stubs the bar out of page tests; here it is the thing under test.
vi.unmock("./StatusBar");
vi.mock("../auth/ProfileContext", () => ({ useProfile: () => ({ markets: ["NSE"] }) }));

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });

function stub(answer: (url: string) => unknown) {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => json(answer(url))));
}

afterEach(() => vi.unstubAllGlobals());

describe("status bar", () => {
  it("shows index prices with their change, today's figures and whether money is real", async () => {
    stub((url) => {
      if (url.includes("/quotes/ltp/batch")) return { prices: { NIFTY: 102 } };
      if (url.includes("/candles/history")) return [{ timestamp: "2020-01-01T00:00:00", close: 100 }];
      if (url.includes("/accounts")) return [{ segment: "NSE", max_daily_loss: 1000, live_trading_enabled: false }];
      if (url.includes("/dhan/token-expiry")) return { token_expires_at: null };
      return [];
    });
    render(<StatusBar />);
    await waitFor(() => expect(screen.getAllByText("+2.00%").length).toBeGreaterThan(0));
    await waitFor(() => expect(screen.getByText("PAPER")).toBeInTheDocument());
    expect(screen.getByText("0%")).toBeInTheDocument();
    expect(screen.getByText("Prices ok")).toBeInTheDocument();
  });

  it("stays up when the answers are not the shape it expects", async () => {
    stub(() => ({}));
    render(<StatusBar />);
    await waitFor(() => expect(screen.getByText("Prices ok")).toBeInTheDocument());
    // Nothing made up: with no readable trades it claims neither paper nor live.
    expect(screen.queryByText("PAPER")).not.toBeInTheDocument();
    expect(screen.queryByText("LIVE")).not.toBeInTheDocument();
  });
});
