import type { DeepPartial, Styles } from "klinecharts";
import { ACCENT, BUY, SELL } from "./colors";

// klinecharts draws to a canvas, which cannot read CSS variables, so the theme is two literal sets
// that match the app's tokens. The choice follows the person's system light/dark setting.

type Palette = { text: string; dim: string; border: string; raised: string; bg: string };

const DARK: Palette = { text: "#e6edf3", dim: "#93a1b1", border: "#263241", raised: "#1c2530", bg: "#0e1319" };
const LIGHT: Palette = { text: "#131a22", dim: "#4a5866", border: "#d8dee6", raised: "#eef1f5", bg: "#ffffff" };

// Same "canvas can't read CSS variables" reason as the palettes above - literal copies of
// design/tokens.css's --font-sans/--font-mono. Keep these in sync if that file's font stacks ever
// change. Mono goes wherever the chart is showing a price/time (axes, OHLC tooltip, price marks,
// crosshair) - the same choice the rest of the app already makes for numbers (see base.css's
// `.num`, used for every other price on screen) - sans goes on indicator/overlay labels, which are
// mixed text rather than tabular numbers.
export const FONT_SANS = '"IBM Plex Sans", system-ui, -apple-system, "Segoe UI", sans-serif';
export const FONT_MONO = '"IBM Plex Mono", ui-monospace, "SFMono-Regular", Menlo, monospace';

export const prefersLight = (): boolean => {
  try {
    return window.matchMedia?.("(prefers-color-scheme: light)").matches ?? false;
  } catch {
    return false;
  }
};

const fmt = (n: number): string => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Compact candle read-out: O/H/L/C then the change vs the previous close (or the open on the first bar). */
export function ohlcLegend(
  { prev, current }: { prev: { close: number } | null; current: { open: number; high: number; low: number; close: number } },
): { title: { text: string; color: string }; value: { text: string; color: string } }[] {
  const base = prev ? prev.close : current.open;
  const diff = current.close - base;
  const pct = base ? (diff / base) * 100 : 0;
  const col = diff > 0 ? BUY : diff < 0 ? SELL : "#93a1b1";
  const sign = diff > 0 ? "+" : "";
  const item = (t: string, v: number) => ({ title: { text: t, color: col }, value: { text: fmt(v), color: col } });
  return [
    item("O ", current.open), item("H ", current.high), item("L ", current.low), item("C ", current.close),
    { title: { text: "", color: col }, value: { text: `${sign}${fmt(diff)} (${sign}${pct.toFixed(2)}%)`, color: col } },
  ];
}

export function chartStyles(light: boolean = prefersLight()): DeepPartial<Styles> {
  const c = light ? LIGHT : DARK;
  const accent = light ? "#0a6cb0" : ACCENT;
  return {
    grid: { horizontal: { color: c.border }, vertical: { color: c.border } },
    candle: {
      bar: {
        upColor: BUY, downColor: SELL, noChangeColor: c.dim,
        upBorderColor: BUY, downBorderColor: SELL, noChangeBorderColor: c.dim,
        upWickColor: BUY, downWickColor: SELL, noChangeWickColor: c.dim,
      },
      priceMark: {
        high: { color: c.dim, textFamily: FONT_MONO }, low: { color: c.dim, textFamily: FONT_MONO },
        last: { upColor: BUY, downColor: SELL, noChangeColor: c.dim, text: { color: "#0e1319", family: FONT_MONO } },
      },
      // the OHLC read-out sits over the candles: quiet, not bold white. Short form:
      // "O 22,792.45 H 22,792.50 L 22,792.35 C 22,769.15 -21.10 (-0.09%)"
      tooltip: { text: { color: c.dim, family: FONT_MONO }, custom: ohlcLegend },
    },
    indicator: { tooltip: { text: { color: c.dim, family: FONT_SANS } }, lastValueMark: { show: false, text: { family: FONT_MONO } } },
    xAxis: { axisLine: { color: c.border }, tickLine: { color: c.border }, tickText: { color: c.dim, family: FONT_MONO } },
    yAxis: { axisLine: { color: c.border }, tickLine: { color: c.border }, tickText: { color: c.dim, family: FONT_MONO } },
    separator: { color: c.border },
    crosshair: {
      horizontal: { line: { color: c.dim }, text: { backgroundColor: c.raised, borderColor: c.border, color: c.text, family: FONT_MONO } },
      vertical: { line: { color: c.dim }, text: { backgroundColor: c.raised, borderColor: c.border, color: c.text, family: FONT_MONO } },
    },
    overlay: {
      line: { color: accent },
      rect: { color: "rgba(76, 194, 255, 0.16)", borderColor: accent, borderSize: 1.5 },
      polygon: { color: "rgba(76, 194, 255, 0.16)", borderColor: accent },
      text: { color: c.text, backgroundColor: c.raised, borderColor: c.border, family: FONT_SANS },
      point: { color: accent, borderColor: c.bg, activeColor: accent, activeBorderColor: c.text },
    },
  };
}
