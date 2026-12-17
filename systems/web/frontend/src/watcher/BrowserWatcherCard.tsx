import { useState } from "react";
import { api } from "../api/http";
import { getToken } from "../auth/token";
import { Empty } from "../components/bits";
import { SERVICE_URLS } from "../config";
import { formatDay, formatTime } from "../format";
import { useResource } from "../hooks/useResource";
import { setWatcherEnabled, useWatcherState } from "./useBrowserWatcher";

type Stored = { setup_id: string; symbol: string; bar_at: string; data: { direction: "long" | "short"; grade: string; type: string; entry: number; stop: number; target1: number; target2: number | null; rr: number } };
type Seen = { symbol: string; bar_at: string; reason: string; data: { close?: number; trend_15m?: string; trend_3m?: string } };

const when = (at: string | number) => `${formatDay(new Date(at).toISOString())} ${formatTime(new Date(at).toISOString())}`;

export function BrowserWatcherCard() {
  const watcher = useWatcherState();
  const setups = useResource(() => api<Stored[]>("watcher", "/browser/setups"), [], { pollMs: 30_000 });
  const log = useResource(() => api<Seen[]>("watcher", "/browser/observations?limit=20"), [], { pollMs: 30_000 });
  const [exportError, setExportError] = useState<string | null>(null);

  async function download() {
    setExportError(null);
    try {
      const res = await fetch(`${SERVICE_URLS.watcher}/browser/export.xlsx`, { headers: { Authorization: `Bearer ${getToken()}` } });
      if (!res.ok) throw new Error();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await res.blob());
      link.download = "watcher.xlsx";
      link.click();
      URL.revokeObjectURL(link.href);
    } catch {
      setExportError("The export failed. Try again.");
    }
  }

  const label = { off: "Stopped", waiting: "Running in another tab", running: "Running in this tab", unsupported: "This browser cannot run it" }[watcher.phase];
  return (
    <div className="card" data-testid="browser-watcher">
      <h2 className="section-title">Browser watcher</h2>
      <p className="faint" style={{ marginTop: 0 }}>
        Checks BTCUSD and ETHUSD on every closed 3m candle while this app is open, signed in and the computer is awake. It logs and alerts. It places no orders.
      </p>
      <span className={`pill ${watcher.phase === "running" && watcher.connected && !watcher.error ? "up" : "dn"}`}>{label}</span>{" "}
      <button className={`btn btn-small ${watcher.enabled ? "btn-danger" : "btn-primary"}`} onClick={() => setWatcherEnabled(!watcher.enabled)}>
        {watcher.enabled ? "Stop" : "Start"}
      </button>{" "}
      <button className="btn btn-small" onClick={() => void download()}>Export to Excel</button>
      {watcher.phase === "running" && !watcher.connected && <p className="faint">Connecting to the price stream…</p>}
      {watcher.error && <p className="notice">{watcher.error}</p>}
      {exportError && <p className="notice">{exportError}</p>}
      {Object.entries(watcher.lastBar).map(([symbol, at]) => (
        <p className="faint" key={symbol} style={{ margin: "4px 0 0" }}>{symbol}: last candle {when(at)}</p>
      ))}

      <h3 className="section-title">Setups</h3>
      {setups.data?.length === 0 && <Empty title="No setups yet." />}
      {setups.data?.map((x) => (
        <div className="list-row" key={x.setup_id}>
          <span>
            <span className={`pill ${x.data.direction === "long" ? "up" : "dn"}`}>{x.data.direction}</span> {x.symbol} · grade {x.data.grade}
            <span className="faint" style={{ display: "block", fontSize: 12 }}>{when(x.bar_at)}</span>
          </span>
          <span className="num">entry {x.data.entry} · stop {x.data.stop} · target {x.data.target1}{x.data.target2 === null ? "" : ` / ${x.data.target2}`} · {x.data.rr}R</span>
        </div>
      ))}

      <h3 className="section-title">Log</h3>
      {log.data?.length === 0 && <Empty title="Nothing logged yet." />}
      {log.data?.map((o) => (
        <div className="list-row" key={`${o.symbol}-${o.bar_at}`}>
          <span>
            {o.symbol} · {o.reason}
            <span className="faint" style={{ display: "block", fontSize: 12 }}>
              {when(o.bar_at)} · 15m {o.data.trend_15m ?? "n/a"} · 3m {o.data.trend_3m ?? "n/a"}
            </span>
          </span>
          <span className="num">{o.data.close}</span>
        </div>
      ))}
    </div>
  );
}
