import type { CustomScreenRunResult, OiRow, ScreenerRow, ZoneScanRow } from "../api/types";
import { csvCell } from "./portfolioModel";
import { ACTIVITY_LABEL, PROXIMITY_LABEL, REGIME_LABEL, sideActivity, type OptionSide } from "./scanModel";
import type { TradeFilter } from "./scanTradeStatus";

// ---- saved filter presets (kept in this browser) -----------------------------------------------------------------------------------------------

export type Preset<F> = { name: string; filters: F; trade: TradeFilter };

/** A preset saved before a filter existed gets that filter's default, so an old one still applies cleanly. */
export function loadPresets<F extends object>(key: string, defaults: F): Preset<F>[] {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    if (!Array.isArray(raw)) return [];
    return raw
      .filter((p) => p && typeof p.name === "string" && p.filters && typeof p.filters === "object")
      .map((p) => ({ name: p.name, filters: { ...defaults, ...p.filters }, trade: p.trade ?? "any" }));
  } catch {
    return [];
  }
}

export function storePresets<F>(key: string, presets: Preset<F>[]): void {
  try {
    localStorage.setItem(key, JSON.stringify(presets));
  } catch {
    // storage full or blocked: the presets last until the page is closed
  }
}

/** Saving under a name already in use replaces that preset. */
export const withPreset = <F>(presets: Preset<F>[], next: Preset<F>): Preset<F>[] =>
  [...presets.filter((p) => p.name !== next.name), next].sort((a, b) => a.name.localeCompare(b.name));

/** The preset that matches what is on screen, if any. */
export function matchingPreset<F extends object>(presets: Preset<F>[], filters: F, trade: TradeFilter): Preset<F> | undefined {
  const keys = Object.keys(filters) as (keyof F)[];
  return presets.find((p) => p.trade === trade && keys.every((k) => Object.is(p.filters[k], filters[k])));
}

// ---- export ------------------------------------------------------------------------------------------------------------------------------------

type Cell = string | number | null | undefined;
const csv = (head: string[], rows: Cell[][]) => [head, ...rows].map((r) => r.map(csvCell).join(",")).join("\r\n");

/** "Writing", or "Writing (likely)" when it was worked out from the stock's price. */
function reading(side: OptionSide, r: OiRow): string | null {
  const read = sideActivity(side, side === "call" ? r.call_activity : r.put_activity, side === "call" ? r.call_buildup : r.put_buildup);
  return read ? `${ACTIVITY_LABEL[read.activity]}${read.measured ? "" : " (likely)"}` : null;
}

export function oiCsv(rows: OiRow[], zones: Record<string, ZoneScanRow>, date: string): string {
  return csv(
    ["Symbol", "Date", "Price", "Price change %", "Call OI", "Put OI", "Call OI change %", "Put OI change %", "Call reading", "Put reading", "Put/call", "Zone tier", "Zone"],
    rows.map((r) => [
      r.symbol, date, r.spot_price, r.price_change_pct, r.total_call_oi, r.total_put_oi, r.call_oi_change_pct, r.put_oi_change_pct,
      reading("call", r), reading("put", r), r.pcr, zones[r.symbol]?.tier, zones[r.symbol]?.zone_kind,
    ]),
  );
}

export function screenerCsv(rows: ScreenerRow[], date: string): string {
  return csv(
    ["Symbol", "Date", "Close", "5-day %", "20-day %", "ADX", "Trend", "52-week", "RS rank", "3-month %", "12-1 month %", "vs 20-day EMA %", "RSI(3)", "ATR %", "Traded value (Cr/day)"],
    rows.map((r) => [
      r.symbol, date, r.close, r.pct_change_5d, r.pct_change_20d, r.adx, r.regime ? REGIME_LABEL[r.regime] : null, r.proximity ? PROXIMITY_LABEL[r.proximity] : null,
      r.rs_12m_pctile, r.ret_3m_pct, r.mom_12_1_pct, r.dist_ema20_pct, r.rsi3, r.atr_pct, r.avg_turnover_cr,
    ]),
  );
}

export function matchesCsv(matches: CustomScreenRunResult["matches"], date: string | null): string {
  return csv(["Symbol", "Date", "Exchange", "Close"], matches.map((m) => [m.symbol, date, m.exchange, m.close]));
}

export function downloadCsv(filename: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
