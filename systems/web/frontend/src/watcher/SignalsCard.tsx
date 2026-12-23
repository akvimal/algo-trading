import { useState } from "react";
import { api } from "../api/http";
import { Empty, ErrorNotice, Skeleton } from "../components/bits";
import { formatPnl, formatPrice, formatTime, istDayKey, tone } from "../format";
import { useResource } from "../hooks/useResource";

type Signal = {
  id: number; symbol: string; rules_version: string; bar_at: string; direction: "long" | "short";
  entry: number; initial_stop: number; stop: number; status: string; status_reason: string | null;
  entry_premium: number | null; exit_premium: number | null; exit_reason: string | null; pnl: number | null;
};

const STATUS: Record<string, string> = {
  placing: "Placing", open: "Open", closed: "Closed", skipped: "Skipped", not_placed: "Not placed", rejected: "Refused", failed: "Failed",
};
const EXIT: Record<string, string> = {
  spot_stop_loss: "stop hit", square_off: "square-off", manual: "closed by hand",
};

/** bar_at is the candle's start; the cross is known at its close, the candle length being the end of the rules name. */
function crossTime(s: Signal) {
  const minutes = Number(/-(\d+)m-v\d+$/.exec(s.rules_version)?.[1] ?? 0);
  return formatTime(new Date(new Date(s.bar_at).getTime() + minutes * 60_000).toISOString());
}

export function SignalsCard() {
  const today = istDayKey(new Date());
  const [day, setDay] = useState(today);
  const signals = useResource(() => api<Signal[]>("watcher", `/journal/ema?date=${day}`), [day], { pollMs: day === today ? 30_000 : undefined });
  const move = (by: number) => setDay(new Date(Date.parse(`${day}T00:00:00Z`) + by * 86_400_000).toISOString().slice(0, 10));
  const rows = signals.data;
  const traded = rows?.filter((s) => s.pnl != null && s.status === "closed") ?? [];
  const total = traded.reduce((sum, s) => sum + (s.pnl ?? 0), 0);

  return (
    <div className="card" data-testid="ema-signals">
      <h2 className="section-title">EMA 14/20 signals</h2>
      <div className="field-row">
        <button className="btn btn-small" aria-label="Previous day" onClick={() => move(-1)}>‹</button>
        <label className="field">
          Day
          <input type="date" value={day} max={today} onChange={(e) => e.target.value && setDay(e.target.value)} />
        </label>
        <button className="btn btn-small" aria-label="Next day" disabled={day >= today} onClick={() => move(1)}>›</button>
      </div>
      {signals.error && <ErrorNotice error={signals.error} onRetry={signals.reload} />}
      {!rows && signals.loading && <Skeleton />}
      {rows?.length === 0 && <Empty title="No signals on this day." />}
      {traded.length > 0 && (
        <p className="faint">
          {traded.length} closed trade{traded.length === 1 ? "" : "s"}, <span className={tone(total)}>{formatPnl(total)}</span>
        </p>
      )}
      {rows?.map((s) => (
        <div className="list-row" key={s.id}>
          <span>
            <span className={`pill ${s.direction === "long" ? "up" : "dn"}`}>{s.direction}</span> {s.symbol} · {STATUS[s.status] ?? s.status}
            <span className="faint" style={{ display: "block", fontSize: 12 }}>
              {crossTime(s)} · EMA 14 crossed {s.direction === "long" ? "above" : "below"} EMA 20 · price {formatPrice(s.entry)} · stop {formatPrice(s.initial_stop)}
              {s.stop !== s.initial_stop && ` → ${formatPrice(s.stop)}`}
            </span>
            {(s.status_reason || s.entry_premium != null) && (
              <span className="faint" style={{ display: "block", fontSize: 12 }}>
                {s.status_reason ?? `premium ${formatPrice(s.entry_premium)}${s.exit_premium != null ? ` → ${formatPrice(s.exit_premium)}` : ""}`}
                {s.exit_reason && ` · ${EXIT[s.exit_reason] ?? s.exit_reason.replace(/_/g, " ")}`}
              </span>
            )}
          </span>
          {s.pnl != null && <span className={`num ${tone(s.pnl)}`}>{formatPnl(s.pnl)}</span>}
        </div>
      ))}
    </div>
  );
}
