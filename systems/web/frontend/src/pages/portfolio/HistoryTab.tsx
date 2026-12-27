import { useState } from "react";
import { Empty, Signed } from "../../components/bits";
import { TradeListItem } from "../../components/TradeListItem";
import { formatPnl, istDayKey } from "../../format";
import { NO_FILTER, filterTrades, tradesCsv, type HistoryFilter, type Trade } from "../portfolioModel";

function download(trades: Trade[]) {
  const url = URL.createObjectURL(new Blob([tradesCsv(trades)], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `trades-${istDayKey(new Date())}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

export function HistoryTab({ trades, onSaved }: { trades: Trade[]; onSaved: () => void }) {
  const [filter, setFilter] = useState<HistoryFilter>(NO_FILTER);
  const set = (part: Partial<HistoryFilter>) => setFilter((f) => ({ ...f, ...part }));
  if (trades.length === 0) return <Empty title="No closed trades yet">Once you close a trade it is listed here with its result and costs.</Empty>;
  const shown = filterTrades(trades, filter);
  const total = shown.reduce((sum, t) => sum + t.pnl, 0);
  return (
    <div className="card" data-testid="history">
      <div className="history-filters">
        <input aria-label="Filter by symbol" placeholder="Symbol" value={filter.symbol} onChange={(e) => set({ symbol: e.target.value })} />
        <select aria-label="Filter by result" value={filter.result} onChange={(e) => set({ result: e.target.value as HistoryFilter["result"] })}>
          <option value="all">All results</option>
          <option value="win">Profits</option>
          <option value="loss">Losses</option>
        </select>
        <input type="date" aria-label="From date" value={filter.from} onChange={(e) => set({ from: e.target.value })} />
        <input type="date" aria-label="To date" value={filter.to} onChange={(e) => set({ to: e.target.value })} />
        <button className="btn" onClick={() => download(shown)} disabled={shown.length === 0}>Export CSV</button>
        <span className="history-total" data-testid="history-total">
          <span className="faint">{shown.length} of {trades.length} trades</span> <Signed value={total} text={formatPnl(total)} />
        </span>
      </div>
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
      {shown.length === 0 && <p className="faint">No trades match these filters.</p>}
      {shown.map((t) => (
        <TradeListItem key={t.id} trade={t} onSaved={onSaved} />
      ))}
    </div>
  );
}
