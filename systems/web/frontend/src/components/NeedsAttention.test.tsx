import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import type { ManualSession } from "../api/types";
import { NeedsAttention } from "./NeedsAttention";

afterEach(() => vi.unstubAllGlobals());

const session = (unreviewed: number) => ({ date: "2026-12-24", trades: 3, unreviewed }) as ManualSession;

function show(expiresAt: string | null, sessions: ManualSession[]) {
  const fetch = vi.fn(async () => new Response(JSON.stringify({ token_expires_at: expiresAt }), { status: 200, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fetch);
  const view = render(
    <MemoryRouter>
      <NeedsAttention sessions={sessions} />
    </MemoryRouter>,
  );
  return { ...view, fetch };
}

it("draws nothing when nothing is waiting", async () => {
  const { container, fetch } = show(null, [session(0)]);
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

it("names an expired token and the trades still to review", async () => {
  show("2020-01-01T00:00:00Z", [session(2), session(1)]);
  expect(await screen.findByText(/token has expired/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /3 trades from your recent sessions not reviewed yet/ })).toHaveAttribute("href", "/performance?tab=review&section=journal");
});
