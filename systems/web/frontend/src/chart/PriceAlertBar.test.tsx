import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PriceAlertBar, directionTo } from "./PriceAlertBar";

function Harness({ price }: { price: number | null }) {
  const [value, setValue] = useState("1000");
  return (
    <MemoryRouter>
      <PriceAlertBar exchange="NSE" symbol="RELIANCE" price={price} value={value} onValue={setValue} picking={false} onPicking={() => undefined} onClose={() => undefined} />
    </MemoryRouter>
  );
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

afterEach(() => vi.unstubAllGlobals());

describe("directionTo", () => {
  it("waits for the price to move towards the level", () => {
    expect(directionTo(1010, 1000)).toBe("above");
    expect(directionTo(990, 1000)).toBe("below");
    expect(directionTo(1000, 1000)).toBe("cross");
    expect(directionTo(1000, null)).toBe("cross");
  });
});

describe("PriceAlertBar", () => {
  it("adds a one-off alert in the direction of the level", async () => {
    const sent: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      const body = JSON.parse(init!.body as string);
      sent.push(body);
      return json({ id: "a1", ...body }, 201);
    }));
    const user = userEvent.setup();
    render(<Harness price={1000} />);
    const input = screen.getByRole("textbox", { name: "Alert price" });
    await user.clear(input);
    await user.type(input, "1,025");
    await user.click(screen.getByRole("button", { name: "Add alert" }));
    expect(sent).toEqual([{ exchange: "NSE", symbol: "RELIANCE", target_price: 1025, direction: "above", repeat: false }]);
    expect((await screen.findByRole("status")).textContent).toContain("RELIANCE goes above");
    expect((screen.getByRole("button", { name: "Add alert" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows why the server refused", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "Set your Telegram chat first." }, 400)));
    const user = userEvent.setup();
    render(<Harness price={990} />);
    await user.click(screen.getByRole("button", { name: "Add alert" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Set your Telegram chat first.");
  });
});
