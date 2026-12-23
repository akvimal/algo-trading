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

type Zone = {
  id: number; symbol: string; rules_version: string; bar_at: string; direction: "long" | "short";
  zone_kind: string; zone_tf: string | null; reason: string; entry: number | null; initial_stop: number | null; target: number | null;
  status: string; status_reason: string | null; exit_reason: string | null; pnl: number | null;
  moves: { field: "stop" | "target"; to: number }[];
};

const STATUS: Record<string, string> = {
  placing: "Placing", open: "Open", closed: "Closed", skipped: "Skipped", not_placed: "Not placed", rejected: "Refused", failed: "Failed",
};
const EXIT: Record<string, string> = {
  spot_stop_loss: "stop hit", spot_target: "target hit", square_off: "square-off", manual: "closed by hand",
};

/** One line of the list, whichever watch it came from. */
type Row = {
  key: string; at: string; symbol: string; direction: "long" | "short"; source: "EMA" | "Zone";
  status: string; detail: string; note: string; pnl: number | null;
};

const exit = (reason: string | null) => (reason ? EXIT[reason] ?? reason.replace(/_/g, " ") : null);

function emaRow(s: Signal): Row {
  const premium = s.entry_premium != null && `premium ${formatPrice(s.entry_premium)}${s.exit_premium != null ? ` → ${formatPrice(s.exit_premium)}` : ""}`;
  return {
    key: `ema-${s.id}`, at: closeTime(s), symbol: s.symbol, direction: s.direction, source: "EMA", status: s.status, pnl: s.pnl,
    detail: `EMA 14 crossed ${s.direction === "long" ? "above" : "below"} EMA 20 · price ${formatPrice(s.entry)} · stop ${formatPrice(s.initial_stop)}${s.stop !== s.initial_stop ? ` → ${formatPrice(s.stop)}` : ""}`,
    note: [s.status_reason ?? premium, exit(s.exit_reason)].filter(Boolean).join(" · "),
  };
}

function zoneRow(z: Zone): Row {
  const moved = z.moves.filter((m) => m.field === "stop").slice(-1)[0]?.to;
  return {
    key: `zone-${z.id}`, at: closeTime(z), symbol: z.symbol, direction: z.direction, source: "Zone", status: z.status, pnl: z.pnl,
    detail: `${z.zone_tf ? `${z.zone_tf.replace("min", "m")} ` : ""}${z.zone_kind.replace(/_/g, " ")} zone · price ${formatPrice(z.entry)} · stop ${formatPrice(z.initial_stop)}${moved != null ? ` → ${formatPrice(moved)}` : ""} · target ${formatPrice(z.target)}`,
    note: [z.status === "skipped" ? z.reason : z.status_reason, exit(z.exit_reason)].filter(Boolean).join(" · "),
  };
}

/** bar_at is the candle's start; the signal is known at its close, the candle length being the end of the rules name. */
function closeTime(s: { bar_at: string; rules_version: string }) {
  const minutes = Number(/-(\d+)m-v\d+$/.exec(s.rules_version)?.[1] ?? 0);
  return formatTime(new Date(new Date(s.bar_at).getTime() + minutes * 60_000).toISOString());
}

export function SignalsCard() {
  const today = istDayKey(new Date());
  const [day, setDay] = useState(today);
  const signals = useResource(() => api<Signal[]>("watcher", `/journal/ema?date=${day}`), [day], { pollMs: day === today ? 30_000 : undefined });
  const zones = useResource(() => api<Zone[]>("watcher", `/journal/setups?date=${day}&snapshot=false`), [day], { pollMs: day === today ? 30_000 : undefined });
  const [rejected, setRejected] = useState(false);
  const move = (by: number) => setDay(new Date(Date.parse(`${day}T00:00:00Z`) + by * 86_400_000).toISOString().slice(0, 10));
  // Either list alone is still worth showing if the other cannot be read.
  const all = [...(signals.data ?? []).map(emaRow), ...(zones.data ?? []).map(zoneRow)].sort((a, b) => a.at.localeCompare(b.at));
  // A zone touch that failed the rules is not a setup: there can be hundreds in a day, so they are opt-in.
  const touches = all.filter((r) => r.source === "Zone" && r.status === "skipped").length;
  const rows = rejected ? all : all.filter((r) => !(r.source === "Zone" && r.status === "skipped"));
  const loaded = !!signals.data && !!zones.data;
  const traded = all.filter((s) => s.pnl != null && s.status === "closed");
  const total = traded.reduce((sum, s) => sum + (s.pnl ?? 0), 0);

  return (
    <div className="card" data-testid="ema-signals">
      <h2 className="section-title">Signals</h2>
      <div className="field-row">
        <button className="btn btn-small" aria-label="Previous day" onClick={() => move(-1)}>‹</button>
        <label className="field">
          Day
          <input type="date" value={day} max={today} onChange={(e) => e.target.value && setDay(e.target.value)} />
        </label>
        <button className="btn btn-small" aria-label="Next day" disabled={day >= today} onClick={() => move(1)}>›</button>
      </div>
      {signals.error && <ErrorNotice error={signals.error} onRetry={signals.reload} />}
      {zones.error && <ErrorNotice error={zones.error} onRetry={zones.reload} />}
      {!loaded && (signals.loading || zones.loading) && <Skeleton />}
      {touches > 0 && (
        <label className="check">
          <input type="checkbox" checked={rejected} onChange={(e) => setRejected(e.target.checked)} />
          <span>Show rejected zone touches ({touches})</span>
        </label>
      )}
      {loaded && rows.length === 0 && <Empty title="No signals on this day." />}
      {traded.length > 0 && (
        <p className="faint">
          {traded.length} closed trade{traded.length === 1 ? "" : "s"}, <span className={tone(total)}>{formatPnl(total)}</span>
        </p>
      )}
      {rows.map((r) => (
        <div className="list-row" key={r.key}>
          <span>
            <span className={`pill ${r.direction === "long" ? "up" : "dn"}`}>{r.direction}</span> {r.symbol} · {r.source} · {STATUS[r.status] ?? r.status}
            <span className="faint" style={{ display: "block", fontSize: 12 }}>
              {r.at} · {r.detail}
            </span>
            {r.note && <span className="faint" style={{ display: "block", fontSize: 12 }}>{r.note}</span>}
          </span>
          {r.pnl != null && <span className={`num ${tone(r.pnl)}`}>{formatPnl(r.pnl)}</span>}
        </div>
      ))}
    </div>
  );
}
