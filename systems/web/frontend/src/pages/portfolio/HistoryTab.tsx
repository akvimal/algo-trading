import { Empty } from "../../components/bits";
import { TradeListItem } from "../../components/TradeListItem";
import type { Trade } from "../portfolioModel";

export function HistoryTab({ trades, onSaved }: { trades: Trade[]; onSaved: () => void }) {
  if (trades.length === 0) return <Empty title="No closed trades yet">Once you close a trade it is listed here with its result and costs.</Empty>;
  return (
    <div className="card" data-testid="history">
      <p className="faint" style={{ margin: "0 0 4px", fontSize: 12 }}>
        Tap a trade to tag it, add a note or review it. R is the result against the risk taken: the stop set at entry (for options, the premium stop as it last stood). It shows – when there was no such stop.
      </p>
      <div className="trade-head faint" aria-hidden="true">
        <span>Contract</span>
        <span className="trade-figs">
          {["Qty", "Entry", "Exit", "Held", "R"].map((h) => (
            <span key={h} className="trade-fig">{h}</span>
          ))}
        </span>
        <span className="trade-pnl">Net P&amp;L</span>
      </div>
      {trades.map((t) => (
        <TradeListItem key={t.id} trade={t} onSaved={onSaved} />
      ))}
    </div>
  );
}
