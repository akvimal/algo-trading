import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OrderCosts } from "./OrderCosts";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const stub = (margin: () => Response) => {
  const urls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    return url.includes("/order-charges") ? json({ total: 58.4 }) : margin();
  }));
  return urls;
};
const show = (segment: "NSE" | "MCX" = "NSE") => render(<OrderCosts segment={segment} instrument="spot" symbol="SBIN" side="BUY" units={100} price={800} holdOvernight={false} />);

afterEach(() => vi.unstubAllGlobals());

describe("OrderCosts", () => {
  it("shows value, margin and charges for the order", async () => {
    const urls = stub(() => json({ raw: { totalMargin: 16000 } }));
    show();
    const box = screen.getByTestId("order-costs");
    expect(box.textContent).toContain("Quantity 100");
    await waitFor(() => expect(box.textContent).toContain("Margin (Dhan)"), { timeout: 3000 });
    expect(box.textContent).toContain("Charges about");
    expect(urls.find((u) => u.includes("/dhan/margin/order"))).toContain("symbol=SBIN&action=BUY&quantity=100&price=800&carry=false");
  });

  it("says when the margin cannot be had, and still shows the charges", async () => {
    stub(() => json({ detail: "Dhan token expired" }, 502));
    show();
    const box = screen.getByTestId("order-costs");
    await waitFor(() => expect(box.textContent).toContain("Margin not available: Dhan token expired"), { timeout: 3000 });
    expect(box.textContent).toContain("Charges about");
  });

  it("does not ask for a margin on MCX", async () => {
    const urls = stub(() => json({ raw: {} }));
    show("MCX");
    await waitFor(() => expect(screen.getByTestId("order-costs").textContent).toContain("Charges about"), { timeout: 3000 });
    expect(urls.some((u) => u.includes("/dhan/margin"))).toBe(false);
  });
});
