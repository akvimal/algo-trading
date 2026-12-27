import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/http";
import { groupsApi, positionsApi } from "../api/rupees";
import type { Account } from "../api/types";
import { useProfile } from "../auth/ProfileContext";
import { Signed } from "../components/bits";
import { formatInr, formatPct, formatPnl, formatPrice } from "../format";
import { useResource } from "../hooks/useResource";
import { dayPnl } from "../pages/todayModel";
import { dayChangePct, lossUsed, openRisk, previousClose, sessionLeft, tokenState } from "./statusBarModel";

const INDICES = ["NIFTY", "BANKNIFTY", "INDIA VIX"];
const NAMES: Record<string, string> = { "INDIA VIX": "VIX" };
const POLL_MS = 30_000;

type Candle = { timestamp: string; close: number };
const asList = <T,>(rows: T[] | undefined): T[] => (Array.isArray(rows) ? rows : []);

const loadPrices = () =>
  api<{ prices: Record<string, number> }>("marketData", "/quotes/ltp/batch", { method: "POST", json: { exchange: "NSE", symbols: INDICES } });

async function loadDaily(): Promise<Record<string, Candle[]>> {
  const from = new Date(Date.now() - 14 * 86_400_000).toISOString().slice(0, 10);
  const rows = await Promise.all(
    INDICES.map((s) => api<Candle[]>("marketData", `/candles/history?exchange=NSE&symbol=${encodeURIComponent(s)}&interval=daily&from=${from}`).catch(() => [] as Candle[])),
  );
  return Object.fromEntries(INDICES.map((s, i) => [s, Array.isArray(rows[i]) ? rows[i] : []]));
}

async function loadBook() {
  const [accounts, positions, groups] = await Promise.all([
    api<Account[]>("execution", "/accounts?with_unrealized=false"),
    positionsApi("/positions?with_live_pnl=true&limit=200"),
    groupsApi("/option-groups?with_live_pnl=true&limit=200"),
  ]);
  return { accounts, positions, groups };
}

const SEGMENT_OF: Record<string, string> = { GOLDM: "MCX", CRUDEOILM: "MCX", GOLD: "MCX", CRUDEOIL: "MCX", BTCUSD: "CRYPTO", ETHUSD: "CRYPTO" };

/** Ctrl K (or Cmd K) from anywhere, type a symbol, Enter: its chart opens. */
function SymbolSearch() {
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <form
      role="search"
      className="status-search"
      onSubmit={(e) => {
        e.preventDefault();
        const symbol = text.trim().toUpperCase();
        if (!symbol) return;
        navigate(`/trade?symbol=${encodeURIComponent(symbol)}&segment=${SEGMENT_OF[symbol] ?? "NSE"}`);
        setText("");
        input.current?.blur();
      }}
    >
      <input ref={input} aria-label="Open a symbol's chart" placeholder="Symbol  Ctrl K" value={text} onChange={(e) => setText(e.target.value)} />
    </form>
  );
}

/** Index prices, today's money and risk, and whether the data feed is working, on every page. */
export function StatusBar() {
  const { markets } = useProfile();
  const prices = useResource(loadPrices, [], { pollMs: POLL_MS });
  const daily = useResource(loadDaily, [], { pollMs: 15 * 60_000 });
  const book = useResource(loadBook, [], { pollMs: POLL_MS });
  const token = useResource(() => api<{ token_expires_at: string | null }>("marketData", "/dhan/token-expiry"), [], { pollMs: 5 * 60_000 });

  const now = new Date();
  const left = sessionLeft(now);
  const positions = asList(book.data?.positions).filter((p) => markets.includes(p.segment));
  const groups = asList(book.data?.groups).filter((g) => markets.includes(g.segment ?? "NSE"));
  const accounts = asList(book.data?.accounts).filter((a) => markets.includes(a.segment));
  const pnl = book.data ? dayPnl(positions, groups, now).total : null;
  const risk = book.data ? openRisk(positions, groups) : null;
  const loss = book.data ? lossUsed(accounts, positions, now) : null;
  const live = accounts.some((a) => a.live_trading_enabled);
  const tokenInfo = tokenState(token.data?.token_expires_at, now);

  return (
    <div className="status-bar" role="group" aria-label="Market and account status">
      {INDICES.map((s) => {
        const bars = daily.data?.[s] ?? [];
        const live = prices.data?.prices?.[s];
        // No live price: show the last day's close, and say that is what it is.
        const ltp = live ?? bars[bars.length - 1]?.close;
        const change = ltp == null ? null : dayChangePct(ltp, live == null ? bars[bars.length - 2]?.close ?? null : previousClose(bars, live, now));
        return (
          <span key={s} className="status-item">
            <span className="faint">{NAMES[s] ?? s}</span>
            <span className="num">{formatPrice(ltp)}</span>
            {change != null && <Signed className="num" value={change} text={formatPct(change, 2, true)} />}
          </span>
        );
      })}
      <span className="status-item dim">{left ? `NSE open · ${left} left` : "NSE closed"}</span>
      <span className="status-gap" />
      <SymbolSearch />
      <span className="status-item">
        <span className="faint">Day P&amp;L</span>
        {pnl == null ? <span className="num">–</span> : <Signed className="num" value={pnl} text={formatPnl(pnl)} />}
      </span>
      <span className="status-item" title={risk?.unpriced ? "Open trades with no rupee figure for their stop (no stop, or an option stopped on the underlying's price)" : undefined}>
        <span className="faint">Open risk</span>
        <span className="num">{risk ? formatInr(risk.amount) : "–"}</span>
        {risk && risk.unpriced > 0 && <span className="status-warn">+{risk.unpriced} not counted</span>}
      </span>
      <span className="status-item">
        <span className="faint">Loss limit</span>
        <span className={`num${loss && loss.fraction >= 0.8 ? " status-warn" : ""}`}>{loss ? `${Math.round(loss.fraction * 100)}%` : book.data ? "not set" : "–"}</span>
      </span>
      {prices.error ? <span className="status-item status-warn">{daily.data?.NIFTY?.length ? "Showing last close" : "Prices unavailable"}</span> : <span className="status-item dim">{prices.data ? "Prices ok" : "Prices –"}</span>}
      {tokenInfo && <span className={`status-item ${tokenInfo.tone === "bad" ? "dn" : tokenInfo.tone === "warn" ? "status-warn" : "dim"}`}>{tokenInfo.label}</span>}
      {book.data && <span className={`pill${live ? " dn" : ""}`}>{live ? "LIVE" : "PAPER"}</span>}
    </div>
  );
}
