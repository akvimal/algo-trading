import { useState } from "react";
import { api, ApiError } from "../api/http";
import { squareOffPosition } from "../api/trade";
import type { OptionGroup, Position } from "../api/types";
import { formatPnl, formatPrice } from "../format";
import { Signed } from "./bits";

type Row = {
  id: string;
  name: string;
  side: "BUY" | "SELL";
  quantity: number;
  entry: number | null;
  now: number | null;
  pnl: number | null;
  live: boolean;
  close: () => Promise<unknown>;
};

const rowsOf = (positions: Position[], groups: OptionGroup[]): Row[] => [
  // A leg of an option group is closed with its group, never on its own.
  ...positions
    .filter((p) => p.status === "OPEN" && p.option_group_id == null)
    .map((p): Row => ({
      id: p.id, name: p.symbol, side: p.action, quantity: p.quantity, entry: p.entry_price, now: p.live_price ?? null, pnl: p.unrealized_pnl ?? null,
      live: p.is_live_broker_order === true, close: () => squareOffPosition(p.id),
    })),
  ...groups
    .filter((g) => g.status === "OPEN")
    .map((g): Row => ({
      id: g.id, name: `${g.underlying_symbol} ${g.strategy_type.replace(/_/g, " ")}`, side: g.action, quantity: g.quantity, entry: g.net_debit,
      now: g.live_combined_price ?? null, pnl: g.unrealized_pnl ?? null, live: false, close: () => api("execution", `/option-groups/${g.id}/square-off`, { method: "POST" }),
    })),
];

const price = (v: number | null) => (v == null ? "–" : formatPrice(Math.abs(v)));

/** Every open trade on the segments on screen, with its live result and a way out. A paper trade closes on one click; a live one asks again,
 * because closing a real broker position cannot be taken back. */
export function PositionStrip({ positions, groups, onChanged }: { positions: Position[]; groups: OptionGroup[]; onChanged: () => void }) {
  const [closing, setClosing] = useState<string[]>([]);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const rows = rowsOf(positions, groups);
  if (rows.length === 0) return null;
  const known = rows.filter((r) => r.pnl != null);
  const total = known.length ? known.reduce((sum, r) => sum + (r.pnl as number), 0) : null;

  async function exit(row: Row) {
    if (row.live && confirming !== row.id) return setConfirming(row.id);
    setConfirming(null);
    setClosing((c) => [...c, row.id]);
    setErrors((e) => ({ ...e, [row.id]: "" }));
    try {
      await row.close();
      // Stays "Closing…" until the reload drops the row, so a second click cannot send another exit.
      onChanged();
    } catch (e) {
      setErrors((all) => ({ ...all, [row.id]: e instanceof ApiError ? e.message : "Could not close it" }));
      setClosing((c) => c.filter((id) => id !== row.id));
    }
  }

  return (
    <section className="pos-strip" aria-label="Open positions" data-testid="position-strip">
      <div className="pos-strip-head">
        <strong>Open ({rows.length})</strong>
        <span>
          {known.length < rows.length && <span className="faint">{rows.length - known.length} without a price · </span>}
          P&L <Signed value={total} text={formatPnl(total)} />
        </span>
      </div>
      {rows.map((r) => (
        <div className="pos-strip-row" key={r.id}>
          <span className={`pill ${r.side === "BUY" ? "up" : "dn"}`}>{r.side === "BUY" ? "Buy" : "Sell"}</span>
          <span className="pos-strip-name">
            {r.name} <span className="faint">× {r.quantity}</span>
            {r.live && <span className="pill"> Live</span>}
          </span>
          <span className="faint num">
            {price(r.entry)} → {price(r.now)}
          </span>
          <Signed value={r.pnl} text={formatPnl(r.pnl)} />
          <button className="btn btn-small btn-danger" disabled={closing.includes(r.id)} aria-label={`${confirming === r.id ? "Confirm exit" : "Exit"} ${r.name}`} onClick={() => void exit(r)} onBlur={() => setConfirming((c) => (c === r.id ? null : c))}>
            {closing.includes(r.id) ? "Closing…" : confirming === r.id ? "Confirm live exit" : "Exit"}
          </button>
          {errors[r.id] && (
            <span className="pos-strip-error" role="alert">
              {errors[r.id]}
            </span>
          )}
        </div>
      ))}
    </section>
  );
}
