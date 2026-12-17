import { useEffect, useState } from "react";
import { api } from "../api/http";
import { Empty, ErrorNotice, Skeleton } from "../components/bits";
import { formatDay, formatTime } from "../format";
import { useResource } from "../hooks/useResource";
import { BrowserWatcherCard } from "../watcher/BrowserWatcherCard";

type Config = {
  symbols: string[]; entry_interval: string; structure_interval: string; swing_lookback: number; ob_lookback: number;
  min_risk_reward: number; oi_rule: string; oi_window: string; window_from: string | null; window_to: string | null;
};
type Status = { running: boolean; alive: boolean; heartbeat_at: string | null; config: Config };
type Setup = { setup_id: string; symbol: string; direction: "long" | "short"; bar_at: string; entry: number; stop_loss: number; target: number; risk_reward: number };
type Observation = { symbol: string; interval: string; bar_at: string; outcome: string; reason: string; trend: string | null; oi_score: number | null; close: number | null };

const when = (at: string) => `${formatDay(at)} ${formatTime(at)}`;

export function WatcherPage() {
  const status = useResource(() => api<Status>("watcher", "/status"), [], { pollMs: 10_000 });
  const setups = useResource(() => api<Setup[]>("watcher", "/setups"), [], { pollMs: 30_000 });
  const log = useResource(() => api<Observation[]>("watcher", "/observations"), [], { pollMs: 30_000 });
  const [form, setForm] = useState<Config | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  // Filled once from the server; polling must not overwrite what is being typed.
  useEffect(() => {
    if (status.data && !form) setForm(status.data.config);
  }, [status.data, form]);

  async function send(path: string, json: unknown, done: string) {
    setBusy(true);
    setMessage(null);
    try {
      await api("watcher", path, { method: "PUT", json });
      status.reload();
      setMessage(done);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const change = (patch: Partial<Config>) => setForm((f) => (f ? { ...f, ...patch } : f));
  const pick = (label: string, key: "entry_interval" | "structure_interval" | "oi_rule" | "oi_window", options: [string, string][]) => (
    <label className="field">
      {label}
      <select value={form![key]} onChange={(e) => change({ [key]: e.target.value })}>
        {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
    </label>
  );
  const number = (label: string, key: "swing_lookback" | "ob_lookback" | "min_risk_reward", step = 1) => (
    <label className="field">
      {label}
      <input type="number" step={step} value={form![key]} onChange={(e) => change({ [key]: Number(e.target.value) })} />
    </label>
  );
  const clock = (label: string, key: "window_from" | "window_to") => (
    <label className="field">
      {label}
      <input type="time" value={form![key]?.slice(0, 5) ?? ""} onChange={(e) => change({ [key]: e.target.value || null })} />
    </label>
  );

  const s = status.data;
  return (
    <div className="stack">
      <h1>Setup watcher</h1>
      <BrowserWatcherCard />
      <h2 className="section-title">Server watcher</h2>
      <p className="faint" style={{ margin: 0 }}>
        At each entry candle it reads market structure, order blocks and option open interest, and logs any setup. It runs on the server with this page closed. It places no orders.
      </p>
      {status.error && !s && <ErrorNotice error={status.error} onRetry={status.reload} />}
      {!s && status.loading && <Skeleton />}

      {s && (
        <div className="card" data-testid="watcher-status">
          <span className={`pill ${s.running && s.alive ? "up" : "dn"}`}>{!s.alive ? "Not responding" : s.running ? "Watching" : "Stopped"}</span>{" "}
          <button className={`btn btn-small ${s.running ? "btn-danger" : "btn-primary"}`} disabled={busy} onClick={() => void send("/running", { running: !s.running }, s.running ? "Stopped." : "Started.")}>
            {s.running ? "Stop" : "Start"}
          </button>
          <p className="faint" style={{ margin: "8px 0 0" }}>{s.heartbeat_at ? `Last heartbeat ${when(s.heartbeat_at)}` : "No heartbeat yet"}</p>
        </div>
      )}
      {message && <div className="notice" role="status">{message}</div>}

      {form && (
        <div className="card">
          <h2 className="section-title">Settings</h2>
          <div className="field-row">
            {["BTCUSD", "ETHUSD"].map((sym) => (
              <label className="check" key={sym}>
                <input type="checkbox" checked={form.symbols.includes(sym)} onChange={(e) => change({ symbols: e.target.checked ? [...form.symbols, sym] : form.symbols.filter((x) => x !== sym) })} />
                <span>{sym}</span>
              </label>
            ))}
          </div>
          <div className="field-row">
            {pick("Entry interval", "entry_interval", [["1min", "1m"], ["3min", "3m"], ["5min", "5m"], ["15min", "15m"]])}
            {pick("Structure interval", "structure_interval", [["5min", "5m"], ["15min", "15m"], ["30min", "30m"], ["60min", "1h"]])}
            {pick("Open interest", "oi_rule", [["agree", "Must agree"], ["not_oppose", "Must not oppose"], ["off", "Ignore"]])}
            {pick("OI window", "oi_window", [["5m", "5m"], ["15m", "15m"]])}
          </div>
          <div className="field-row">
            {number("Swing size (candles)", "swing_lookback")}
            {number("Order block lookback", "ob_lookback")}
            {number("Minimum reward to risk", "min_risk_reward", 0.1)}
          </div>
          <div className="field-row">
            {clock("From (India time)", "window_from")}
            {clock("To", "window_to")}
          </div>
          <button className="btn btn-primary btn-small" disabled={busy} onClick={() => void send("/config", form, "Saved. It applies from the next candle.")}>Save</button>
        </div>
      )}

      <div className="card">
        <h2 className="section-title">Setups</h2>
        {setups.data?.length === 0 && <Empty title="No setups yet." />}
        {setups.data?.map((x) => (
          <div className="list-row" key={x.setup_id}>
            <span>
              <span className={`pill ${x.direction === "long" ? "up" : "dn"}`}>{x.direction}</span> {x.symbol}
              <span className="faint" style={{ display: "block", fontSize: 12 }}>{when(x.bar_at)}</span>
            </span>
            <span className="num">entry {x.entry} · stop {x.stop_loss} · target {x.target} · {x.risk_reward}R</span>
          </div>
        ))}
      </div>

      <div className="card">
        <h2 className="section-title">Log</h2>
        {log.data?.length === 0 && <Empty title="Nothing logged yet." />}
        {log.data?.map((o) => (
          <div className="list-row" key={`${o.symbol}-${o.interval}-${o.bar_at}`}>
            <span>
              {o.symbol} · {o.reason}
              <span className="faint" style={{ display: "block", fontSize: 12 }}>
                {when(o.bar_at)} · structure {o.trend ?? "n/a"} · OI {o.oi_score == null ? "n/a" : o.oi_score.toFixed(2)}
              </span>
            </span>
            <span className="num">{o.close}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
