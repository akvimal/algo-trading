/** Wilder's RSI of the last close. Recorded in the log, never used to decide. */
export function rsi(closes: number[], period = 14): number | null {
  if (closes.length <= period) return null;
  let up = 0;
  let down = 0;
  for (let i = 1; i < closes.length; i++) {
    const change = closes[i] - closes[i - 1];
    const weight = i <= period ? 1 / period : null;
    if (weight) {
      up += Math.max(change, 0) * weight;
      down += Math.max(-change, 0) * weight;
    } else {
      up = (up * (period - 1) + Math.max(change, 0)) / period;
      down = (down * (period - 1) + Math.max(-change, 0)) / period;
    }
  }
  return down === 0 ? 100 : Math.round((100 - 100 / (1 + up / down)) * 100) / 100;
}
