import { useState } from "react";
import { formatDay, formatPnl, formatPrice, formatR, formatTime } from "../format";
import type { Trade } from "../pages/portfolioModel";
import { Signed } from "./bits";
import { LEVEL_LABEL } from "../pages/journalModel";
import { TradeJournal } from "./TradeJournal";
import { TradeSnapshots } from "./TradeSnapshots";

export const EXIT_REASONS: Record<string, string> = {
  square_off: "closed at square-off time",
  stop_loss: "stop-loss hit",
  target: "target hit",
  exit_condition: "exit rule fired",
  manual: "closed by you",
  counter_signal: "closed by an opposite signal",
  liquidation: "liquidated",
  combined_stop_loss: "stop-loss hit",
  combined_target: "target hit",
  individual_stop_loss: "stop-loss hit",
  individual_target: "target hit",
  spot_stop_loss: "stop-loss hit",
  spot_target: "target hit",
};

/** An option trade's action is its direction on the underlying, not whether an option was bought or sold, so it is named that way. */
export const DIRECTION = { BUY: "Bullish", SELL: "Bearish" } as const;

/** One closed trade as a row that opens into its journal. The whole header is the button, so
 * the tap target is the row (a phone thumb), and aria-expanded tells a screen reader. */
export function TradeListItem({ trade, onSaved, cta }: { trade: Trade; onSaved: () => void; cta?: string }) {
  const [open, setOpen] = useState(false);
  const d = trade.detail;
  const figures: [string, string][] = d
    ? [["Qty", d.qty == null ? "–" : formatPrice(d.qty)], ["Entry", formatPrice(d.entry)], ["Exit", formatPrice(d.exit)], ["Held", d.held ?? "–"], ["R", formatR(d.r)]]
    : [];
  return (
    <div className="list-block">
      <button className="list-row list-button trade-row" aria-expanded={open} onClick={() => setOpen(!open)}>
        <div className="trade-name" style={{ textAlign: "left" }}>
          <strong>
            {d?.contract ?? trade.symbol} <span className={`pill ${trade.action === "BUY" ? "up" : "dn"}`}>{trade.kind === "group" ? DIRECTION[trade.action] : trade.action}</span>
            {trade.kind === "group" && <span className="pill"> options</span>}
            {trade.setupTag && <span className="pill"> {trade.setupTag}</span>}
            {trade.rootCause && <span className={`pill ${trade.rootCause === "clean" ? "up" : "dn"}`}> {LEVEL_LABEL[trade.rootCause]}</span>}
          </strong>
          <div className="faint" style={{ fontSize: 12 }}>
            {formatDay(trade.exitTime)} {formatTime(trade.exitTime)}
            {trade.exitReason ? ` · ${EXIT_REASONS[trade.exitReason] ?? trade.exitReason}` : ""}
            {trade.charges ? ` · costs ${formatPrice(trade.charges)}` : ""}
            {cta ? ` · ${cta}` : ""}
          </div>
        </div>
        {d && (
          <span className="trade-figs">
            {figures.map(([label, value]) => (
              <span key={label} className="trade-fig">
                <span className="trade-fig-label faint">{label}</span>
                <span className="num">{value}</span>
              </span>
            ))}
          </span>
        )}
        <Signed className="trade-pnl num" value={trade.pnl} text={formatPnl(trade.pnl)} />
      </button>
      {open && (
        <>
          {/* The charts kept with the trade (plan at entry and every update). Read-only here: a new one is taken from the Trade page while the trade is open. */}
          <div style={{ padding: "4px 0 8px" }}>
            <TradeSnapshots trade={{ kind: trade.kind, id: trade.id }} symbol={trade.symbol} segment={trade.segment} levels={() => ({ entry: null, stop: null, target: null })} />
          </div>
          <TradeJournal trade={trade} onSaved={onSaved} />
        </>
      )}
    </div>
  );
}
