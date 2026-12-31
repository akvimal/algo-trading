// The watcher's rules: plain data and pure functions. No page, network or clock code, so the same
// files run in the browser worker, in the replay tool and, later, on a server.

export type Candle = { t: number; open: number; high: number; low: number; close: number }; // t = candle start, ms
export type Direction = "long" | "short";
export type Trend = "up" | "down" | "sideways";
export type Zone = { kind: "demand" | "supply"; low: number; high: number; originT: number };
export type Level = { kind: "support" | "resistance"; price: number };
/** 15m change in total call and put open interest, in percent. Null: unavailable. */
export type Oi = { callPct: number; putPct: number } | null;

export type Config = {
  swingSize: number;
  imbalanceBodyMultiple: number;
  imbalanceBodyShare: number;
  averageBodyCandles: number;
  blockExpiry: number;
  /** How far back "nearest recent 3m swing" looks for Target 1. */
  target1Lookback: number;
  counterTrendRetests: boolean;
};

export const DEFAULT_CONFIG: Config = {
  swingSize: 2,
  imbalanceBodyMultiple: 1.5,
  imbalanceBodyShare: 0.6,
  averageBodyCandles: 20,
  blockExpiry: 20,
  target1Lookback: 40,
  counterTrendRetests: false,
};
