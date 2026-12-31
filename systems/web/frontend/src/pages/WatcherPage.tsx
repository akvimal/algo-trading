import { useEffect, useState } from "react";
import { api } from "../api/http";
import { Empty, ErrorNotice, Skeleton } from "../components/bits";
import { formatDay, formatTime } from "../format";
import { useResource } from "../hooks/useResource";
import { BrowserWatcherCard } from "../watcher/BrowserWatcherCard";
import { SignalsCard } from "../watcher/SignalsCard";

type Config = {
  symbols: string[]; entry_interval: string; structure_interval: string; swing_lookback: number; ob_lookback: number;
  min_risk_reward: number; oi_rule: string; oi_window: string; window_from: string | null; window_to: string | null;
};
type Nse = {
  enabled: boolean; orders_enabled: boolean; interval_minutes: number; configured: boolean; orders_configured: boolean;
  alive: boolean; heartbeat_at: string | null;
};
type Mcx = { enabled: boolean; configured: boolean; alive: boolean; heartbeat_at: string | null };
type Ema = { enabled: boolean; orders_enabled: boolean; configured: boolean; orders_configured: boolean; alive: boolean; heartbeat_at: string | null };
type Status = { running: boolean; alive: boolean; heartbeat_at: string | null; config: Config; nse: Nse; mcx: Mcx; ema: Ema; mcx_ema: Ema };
type Setup = { setup_id: string; symbol: string; direction: "long" | "short"; bar_at: string; entry: number; stop_loss: number; target: number; risk_reward: number };
type Observation = { symbol: string; interval: string; bar_at: string; outcome: string; reason: string; trend: string | null; oi_score: number | null; close: number | null };

const when = (at: string) => `${formatDay(at)} ${formatTime(at)}`;

function NseWatch({ nse, busy, save }: { nse: Nse; busy: boolean; save: (next: Pick<Nse, "enabled" | "orders_enabled" | "interval_minutes">) => void }) {
  const current = { enabled: nse.enabled, orders_enabled: nse.orders_enabled, interval_minutes: nse.interval_minutes };
  return (
    <div className="card" data-testid="nse-watch">
      <h2 className="section-title">NIFTY and BANKNIFTY watch</h2>
      <p className="faint" style={{ marginTop: 0 }}>
        Runs on the server with this page closed. It journals each setup and, with paper orders on, trades options on paper, sized to about 2% of the account at the stop. Open trades are managed even when both are off.
      </p>
      {!nse.configured ? (
        <p>Not set up: the server needs <code>ANALYSIS_KEY</code>.</p>
      ) : (
        <>
          <span className={`pill ${nse.alive ? "up" : "dn"}`}>{nse.alive ? "Running" : "Not responding"}</span>
          <div className="field-row">
            <label className="check">
              <input type="checkbox" checked={nse.enabled} disabled={busy} onChange={(e) => save({ ...current, enabled: e.target.checked })} />
              <span>Judge new candles</span>
            </label>
            <label className="check">
              <input type="checkbox" checked={nse.orders_enabled} disabled={busy || (!nse.orders_configured && !nse.orders_enabled)} onChange={(e) => save({ ...current, orders_enabled: e.target.checked })} />
              <span>Paper orders</span>
            </label>
            <label className="field">
              Trigger candle
              <select value={nse.interval_minutes} disabled={busy} onChange={(e) => save({ ...current, interval_minutes: Number(e.target.value) })}>
                {[1, 3, 5].map((m) => <option key={m} value={m}>{m}m</option>)}
              </select>
            </label>
          </div>
          {!nse.orders_configured && <p className="faint">Paper orders need <code>WATCH_ORDER_SECRET</code> and <code>WATCH_USER_ID</code> on the server.</p>}
        </>
      )}
    </div>
  );
}

function McxWatch({ mcx, busy, save }: { mcx: Mcx; busy: boolean; save: (next: Pick<Mcx, "enabled">) => void }) {
  return (
    <div className="card" data-testid="mcx-watch">
      <h2 className="section-title">GOLDM and CRUDEOILM watch</h2>
      <p className="faint" style={{ marginTop: 0 }}>Runs on the server with this page closed. It judges 5m candles at 5m and 15m zones, with the 15m trend. It only journals setups: no orders and no setup messages.</p>
      {!mcx.configured ? (
        <p>Not set up: the server needs <code>ANALYSIS_KEY</code>.</p>
      ) : (
        <>
          <span className={`pill ${mcx.alive ? "up" : "dn"}`}>{mcx.alive ? "Running" : "Not responding"}</span>
          <div className="field-row">
            <label className="check">
              <input type="checkbox" checked={mcx.enabled} disabled={busy} onChange={(e) => save({ enabled: e.target.checked })} />
              <span>Judge MCX candles</span>
            </label>
          </div>
        </>
      )}
    </div>
  );
}

function EmaWatch({ id, title, about, ema, busy, save }: {
  id: string; title: string; about: string; ema: Ema; busy: boolean; save: (next: Pick<Ema, "enabled" | "orders_enabled">) => void;
}) {
  const current = { enabled: ema.enabled, orders_enabled: ema.orders_enabled };
  return (
    <div className="card" data-testid={id}>
      <h2 className="section-title">{title}</h2>
      <p className="faint" style={{ marginTop: 0 }}>
        {about} With paper orders on it buys ATM calls or puts, sized to lose about 2% of the account at the stop, and trails the stop. Open trades are managed even when both are off.
      </p>
      {!ema.configured ? (
        <p>Not set up: the server needs <code>ANALYSIS_KEY</code>.</p>
      ) : (
        <>
          <span className={`pill ${ema.alive ? "up" : "dn"}`}>{ema.alive ? "Running" : "Not responding"}</span>
          <div className="field-row">
            <label className="check">
              <input type="checkbox" checked={ema.enabled} disabled={busy} onChange={(e) => save({ ...current, enabled: e.target.checked })} />
              <span>Watch for crosses</span>
            </label>
            <label className="check">
              <input type="checkbox" checked={ema.orders_enabled} disabled={busy || (!ema.orders_configured && !ema.orders_enabled)} onChange={(e) => save({ ...current, orders_enabled: e.target.checked })} />
              <span>Paper orders</span>
            </label>
          </div>
        </>
      )}
    </div>
  );
}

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
      {message && <div className="notice" role="status">{message}</div>}
      {s && <NseWatch nse={s.nse} busy={busy} save={(next) => void send("/nse", next, "Saved. It applies from the next candle.")} />}
      {s?.mcx && <McxWatch mcx={s.mcx} busy={busy} save={(next) => void send("/mcx", next, "Saved. It applies from the next candle.")} />}
      {s?.ema && <EmaWatch id="ema-watch" title="NIFTY EMA 14/20 crossover" about="3m candles, entries until 14:00, closed at 15:00, not on expiry day." ema={s.ema} busy={busy} save={(next) => void send("/ema", next, "Saved. It applies from the next candle.")} />}
      {s?.mcx_ema && <EmaWatch id="mcx-ema-watch" title="GOLDM and CRUDEOILM EMA 14/20 crossover" about="5m candles, entries until 22:30, closed at 22:50, not on expiry day." ema={s.mcx_ema} busy={busy} save={(next) => void send("/mcx-ema", next, "Saved. It applies from the next candle.")} />}
      <SignalsCard />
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
