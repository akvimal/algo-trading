// The browser watcher's thread. Delta's public price stream is what wakes it (page timers are slowed
// in hidden tabs); candles and option data still come from market-data. No order code.
import type { OiSummary } from "../api/types";
import { Engine, SYMBOLS, type Deps } from "./engine";
import { NO_OI, nearestExpiry, readOi } from "./oi";
import { DEFAULT_CONFIG, type Candle } from "./types";

export type StartMessage = { token: string; marketData: string; watcher: string };
export type WorkerMessage =
  | { type: "processed"; symbol: string; barT: number }
  | { type: "failed"; message: string | null }
  | { type: "connected"; connected: boolean }
  | { type: "notify"; text: string };

const DELTA_SOCKET = "wss://socket.india.delta.exchange";
const WATCHDOG_MS = 30_000; // notices silence when the price stream itself has stopped
const post = (m: WorkerMessage) => self.postMessage(m);

function deps({ token, marketData, watcher }: StartMessage): Deps {
  async function call<T>(base: string, path: string, body?: unknown): Promise<T> {
    const res = await fetch(`${base}${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: { Authorization: `Bearer ${token}`, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(20_000),
    });
    if (!res.ok) throw new Error(res.status === 401 ? "sign in again" : `${path.split("?")[0]} failed (${res.status})`);
    return (await res.json()) as T;
  }
  const day = (t: number) => new Date(t + 5.5 * 3_600_000).toISOString().slice(0, 10); // India date
  const query = (symbol: string, more: Record<string, string> = {}) => new URLSearchParams({ exchange: "CRYPTO", symbol, ...more }).toString();
  return {
    async candles(symbol, interval, days): Promise<Candle[]> {
      const now = Date.now();
      const rows = await call<{ timestamp: string; open: number; high: number; low: number; close: number }[]>(
        marketData, `/candles/history?${query(symbol, { interval, from: day(now - days * 86_400_000), to: day(now) })}`,
      );
      return rows.map((r) => ({ t: Date.parse(r.timestamp), open: r.open, high: r.high, low: r.low, close: r.close }));
    },
    async oi(symbol, now) {
      const { expiries } = await call<{ expiries: string[] }>(marketData, `/options/expiries?${query(symbol)}`);
      const expiry = nearestExpiry(expiries, now);
      return expiry ? readOi(await call<OiSummary>(marketData, `/options/oi-summary?${query(symbol, { expiry })}`), now) : NO_OI("no option expiry listed");
    },
    lastBars: () => call(watcher, "/browser/last-bars"),
    saveObservations: (rows) => call(watcher, "/browser/observations", rows),
    saveSetup: (body) => call(watcher, "/browser/setups", body),
    saveBlocks: (rows) => call(watcher, "/browser/blocks", rows),
    alert: (key, text) => call(watcher, "/browser/alert", { key, text }),
    notify: (text) => post({ type: "notify", text }),
    processed: (symbol, barT) => post({ type: "processed", symbol, barT }),
    failed: (message) => post({ type: "failed", message }),
  };
}

self.onmessage = (event: MessageEvent<StartMessage>) => {
  const engine = new Engine(deps(event.data), DEFAULT_CONFIG);
  let last = 0;
  const tick = () => {
    const now = Date.now();
    if (now - last < 1_000) return;
    last = now;
    void engine.tick(now);
  };
  const connect = () => {
    const ws = new WebSocket(DELTA_SOCKET);
    ws.onopen = () => {
      post({ type: "connected", connected: true });
      ws.send(JSON.stringify({ type: "subscribe", payload: { channels: [{ name: "v2/ticker", symbols: SYMBOLS }] } }));
    };
    ws.onmessage = tick;
    ws.onclose = () => {
      post({ type: "connected", connected: false });
      setTimeout(connect, 5_000);
    };
  };
  connect();
  setInterval(tick, WATCHDOG_MS);
  tick();
};
