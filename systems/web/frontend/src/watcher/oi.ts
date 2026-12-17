// Turns market-data's option summary into what the rules and the log need.
import { computeOiLevels } from "../chart/oiLevels";
import type { OiSummary } from "../api/types";
import type { Level, Oi } from "./types";

const DAY = 86_400_000;
const ROLL_UTC = 12 * 3_600_000; // 17:30 India time, when the daily options expire
const FRESH_AFTER_ROLL = 30 * 60_000; // two 15m bars

export type OiReading = { oi: Oi; why: string | null; shift15: number | null; levels: Level[]; log: Record<string, number | null> };
export const NO_OI = (why: string): OiReading => ({ oi: null, why, shift15: null, levels: [], log: {} });

export const justRolled = (now: number) => (((now - ROLL_UTC) % DAY) + DAY) % DAY < FRESH_AFTER_ROLL;

/** The first expiry that has not passed yet. */
export const nearestExpiry = (expiries: string[], now: number) => [...expiries].sort().find((e) => Date.parse(`${e}T17:30:00+05:30`) > now) ?? null;

export function readOi(s: OiSummary, now: number): OiReading {
  const pct = (total: number, change: number | null) => (change === null || total - change <= 0 ? null : (change / (total - change)) * 100);
  const call15 = pct(s.total_call_oi, s.total_call_oi_change_15m);
  const put15 = pct(s.total_put_oi, s.total_put_oi_change_15m);
  const both = s.total_call_oi + s.total_put_oi;
  const shift15 =
    s.total_call_oi_change_15m === null || s.total_put_oi_change_15m === null || both === 0
      ? null
      : ((s.total_put_oi_change_15m - s.total_call_oi_change_15m) / both) * 100;
  const rolled = justRolled(now);
  const usable = !rolled && call15 !== null && put15 !== null;
  return {
    oi: usable ? { callPct: call15, putPct: put15 } : null,
    why: usable ? null : rolled ? "waiting for two 15m bars after the 17:30 expiry" : "no 15m change yet",
    shift15: rolled ? null : shift15,
    // The standing walls; a "forming" one is not yet a level.
    levels: computeOiLevels(s).filter((l) => !l.forming).map((l) => ({ kind: l.kind, price: l.strike })),
    log: {
      pcr: s.pcr,
      call_oi: s.total_call_oi,
      put_oi: s.total_put_oi,
      call_pct_15m: rolled ? null : call15,
      put_pct_15m: rolled ? null : put15,
      call_pct_5m: rolled ? null : pct(s.total_call_oi, s.total_call_oi_change_5m),
      put_pct_5m: rolled ? null : pct(s.total_put_oi, s.total_put_oi_change_5m),
      oi_shift: rolled ? null : shift15,
    },
  };
}
