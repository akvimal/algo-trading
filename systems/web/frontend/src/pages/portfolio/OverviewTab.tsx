import { LinkRow } from "../../components/nav";
import type { Book, EquityHistory, LiveEligibility, Performance } from "../../api/types";
import type { Resource } from "../../hooks/useResource";
import { EquityChart } from "../../components/EquityChart";
import { ErrorNotice, Signed, Skeleton } from "../../components/bits";
import { Stat } from "../../components/Stat";
import { formatDay, formatInr, formatPct, formatPnl, formatR, formatTime } from "../../format";
import { breakdowns, curveChange, fillEquityCurve, graduation, monthCalendar, type Trade } from "../portfolioModel";

type Props = {
  equity: Resource<EquityHistory>;
  perf: Resource<Performance>;
  /** Null on the positional book: graduation to live trading is about the everyday account only. */
  elig: Resource<LiveEligibility> | null;
  trades: Trade[] | null;
  book?: Book;
};

export function OverviewTab({ equity, perf, elig, trades, book = "intraday" }: Props) {
  const stats = equity.data?.stats ?? null;
  const change = curveChange(stats);
  const curve = equity.data ? fillEquityCurve(equity.data.points, stats?.since) : [];
  const p = perf.data?.performance ?? null;

  return (
    <div className="stack">
      <div className="card">
        <div className="dim">{book === "positional" ? "Positional account equity" : "Paper account equity"}</div>
        {equity.loading && <Skeleton lines={3} />}
        {equity.error && <ErrorNotice error={equity.error} onRetry={equity.reload} />}
        {equity.data && !stats && <p style={{ margin: "6px 0 0" }}>No equity history yet. It is recorded once a day, so the curve starts after your first trading day ends.</p>}
        {stats && change && (
          <>
            <div className="num" style={{ fontSize: 28, fontWeight: 600 }}>
              {formatInr(stats.latest_equity)}
            </div>
            <div style={{ marginBottom: 12 }}>
              <Signed value={change.amount} text={`${formatPnl(change.amount)} (${formatPct(change.pct, 2, true)})`} />
              <span className="dim"> since {formatDay(stats.since)}</span>
            </div>
            <EquityChart points={curve} baseline={stats.baseline} />
            <div className="stats" style={{ marginTop: 14 }}>
              <Stat label="Biggest fall" value={formatPct(-Math.abs(stats.max_drawdown_pct), 1)} hint="from a peak, measured at day end" />
              <Stat label="Days tracked" value={stats.days_tracked} />
              <Stat label="Peak equity" value={formatInr(stats.peak_equity)} />
            </div>
          </>
        )}
      </div>

      <div className="card">
        <h2 className="section-title" style={{ margin: "0 0 10px" }}>
          How you are doing
        </h2>
        {perf.loading && <Skeleton lines={2} />}
        {perf.error && <ErrorNotice error={perf.error} onRetry={perf.reload} />}
        {perf.data && !p && <p className="dim" style={{ margin: 0 }}>Numbers appear once you have closed a trade on this account.</p>}
        {p && (
          <p className="faint" style={{ margin: "0 0 8px", fontSize: 12 }}>
            Counts your own trades since the last account reset. Strategy and auto-trader trades are left out, so History can list more; the live-trading check also skips trades closed without costs.
          </p>
        )}
        {p && p.trades < 20 && (
          <p className="faint" style={{ margin: "0 0 8px", fontSize: 12 }}>
            Too few trades to read much into these yet: {p.trades} so far.
          </p>
        )}
        {p && (
          <div className="stats">
            <Stat label="Trades" value={p.trades} />
            <Stat label="Win rate" value={formatPct(p.win_rate_pct, 0)} hint={`${p.wins} won, ${p.losses} lost`} />
            <Stat label="Expectancy" value={formatR(p.avg_r)} hint="average result per trade, in units of the risk you took" />
            <Stat label="Profit factor" value={p.profit_factor == null ? "–" : p.profit_factor.toFixed(2)} hint="money won for every rupee lost" />
            <Stat label="Average win" value={formatPnl(p.avg_win)} />
            <Stat label="Average loss" value={formatPnl(p.avg_loss)} />
          </div>
        )}
      </div>

      {elig && <Graduation elig={elig} />}

      {trades != null && trades.length > 0 && <Analysis trades={trades} />}

      <h2 className="section-title">Recent fills</h2>
      {trades == null ? (
        <Skeleton lines={3} />
      ) : trades.length === 0 ? (
        <div className="card dim">No closed trades yet.</div>
      ) : (
        <div className="card">
          {trades.slice(0, 5).map((t) => (
            <div className="list-row" key={t.id}>
              <span>
                <span className={`pill ${t.action === "BUY" ? "up" : "dn"}`}>{t.action}</span> {t.symbol}
                <span className="faint"> {formatTime(t.exitTime)}</span>
              </span>
              <Signed value={t.pnl} text={formatPnl(t.pnl)} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** The calendar and the breakdowns are of the trades listed in History (the recent ones the page loads), not of the equity record. */
function Analysis({ trades }: { trades: Trade[] }) {
  const calendar = monthCalendar(trades);
  return (
    <div className="card" data-testid="analysis">
      <h2 className="section-title" style={{ margin: "0 0 4px" }}>
        Where it came from
      </h2>
      <p className="faint" style={{ margin: "0 0 10px", fontSize: 12 }}>
        Over the {trades.length} closed trade{trades.length === 1 ? "" : "s"} in History. A handful of trades says little.
      </p>
      {calendar && (
        <>
          <strong style={{ fontSize: 13 }}>{new Date(`${calendar.month}-01T12:00:00Z`).toLocaleString("en-IN", { month: "long", year: "numeric" })}</strong>
          <div className="pnl-calendar" style={{ margin: "6px 0 16px" }}>
            {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => (
              <span key={d} className="faint">
                {d}
              </span>
            ))}
            {Array.from({ length: calendar.blanks }, (_, i) => (
              <span key={`blank-${i}`} />
            ))}
            {calendar.days.map((d) => (
              <span key={d.date} className={`pnl-day ${d.pnl == null || d.pnl === 0 ? "" : d.pnl > 0 ? "up" : "dn"}`}>
                <span className="faint">{d.day}</span>
                {d.pnl != null && <Signed className="num" value={d.pnl} text={formatPnl(d.pnl)} />}
              </span>
            ))}
          </div>
        </>
      )}
      <div className="breakdowns">
        {breakdowns(trades).map((b) => (
          <div key={b.title} className="table-scroll">
            <table className="t">
              <thead>
                <tr>
                  <th>{b.title}</th>
                  <th>Won/all</th>
                  <th>Net P&amp;L</th>
                </tr>
              </thead>
              <tbody>
                {b.rows.map((r) => (
                  <tr key={r.label}>
                    <td>{r.label}</td>
                    <td className="num">
                      {r.wins}/{r.trades}
                    </td>
                    <td>
                      <Signed value={r.pnl} text={formatPnl(r.pnl)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </div>
  );
}

function Graduation({ elig }: { elig: Resource<LiveEligibility> }) {
  if (elig.loading) return <Skeleton lines={2} />;
  if (elig.error) return <ErrorNotice error={elig.error} onRetry={elig.reload} />;
  if (!elig.data) return null;
  const g = graduation(elig.data);
  return (
    <div className="card">
      <div className="row">
        <h2 className="section-title" style={{ margin: 0 }}>
          Graduation to live trading
        </h2>
        <span className={`pill ${g.eligible ? "up" : "warn"}`}>
          {g.met} of {g.total}
        </span>
      </div>
      {g.eligible ? (
        <p style={{ marginBottom: 0 }}>You have met every requirement on paper.</p>
      ) : (
        <>
          <p className="dim" style={{ margin: "8px 0" }}>
            Still needed before live trading:
          </p>
          <div>
            {g.unmet.map((r) => (
              <div className="list-row" key={r.key}>
                <span>{r.label}</span>
                <span className="num dim">
                  {r.actual} / {r.required}
                </span>
              </div>
            ))}
          </div>
        </>
      )}
      {!g.enforced && (
        <p className="faint" style={{ fontSize: 12, marginBottom: 0 }}>
          For now this is a guide: it does not block you.
        </p>
      )}
      <LinkRow to="/more/settings?tab=broker" title="Manage live trading" hint="Live trading is switched on in Settings" />
    </div>
  );
}
