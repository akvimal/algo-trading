"""One-off: NIFTY 3min EMA 14/20 crossover over the last 60 trading days. Writes only /tmp/bt/emaxbn.csv."""
import csv
import json
import sys
import time as clock_
import urllib.request
from collections import defaultdict
from datetime import date, datetime, time, timedelta

sys.path[:0] = ["/tmp/bt", "/app"]
import nse_rules  # noqa: E402  (the watcher's, copied)
from app.domain.candle_aggregation import aggregate_candles  # noqa: E402
from app.domain.models import Candle  # noqa: E402

DAYS, TODAY, LOT = 0, date(2026, 12, 22), 30
FIRST, LAST_ENTRY, SQUARE_OFF = time(9, 18), time(14, 0), time(15, 0)
MAX_PER_DAY = 4


def get(path):
    for attempt in range(5):
        try:
            return json.load(urllib.request.urlopen("http://localhost:8000" + path, timeout=120))
        except Exception as exc:  # noqa: BLE001
            if attempt == 4:
                raise
            print("retrying after", exc, flush=True)
            clock_.sleep(20)


one = {}
a = TODAY - timedelta(days=400)
while a <= TODAY:
    b = min(a + timedelta(days=29), TODAY)
    for x in get(f"/candles/history?exchange=NSE&symbol=BANKNIFTY&interval=1min&from={a}&to={b}"):
        one[x["timestamp"]] = Candle(**x)
    a = b + timedelta(days=1)
    clock_.sleep(3)
one = [one[k] for k in sorted(one) if datetime.fromisoformat(k).weekday() < 5 and time(9, 15) <= datetime.fromisoformat(k).time() < time(15, 30)]
three = aggregate_candles(one, "3min", 3)
bars = [{"at": c.timestamp, "open": c.open, "high": c.high, "low": c.low, "close": c.close} for c in three]
by_day = defaultdict(list)
for c in one:
    by_day[date.fromisoformat(c.timestamp[:10])].append((datetime.fromisoformat(c.timestamp), c))
full = sorted(d for d, cs in by_day.items() if len(cs) >= 300)
chosen = [d for d in full if d > date(2025, 12, 22)]


def expiry(day):
    first_next = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    last = first_next - timedelta(days=1)
    tuesday = last - timedelta(days=(last.weekday() - 1) % 7)
    if tuesday > full[-1]:
        return day == tuesday
    d = tuesday
    while d not in full:
        d -= timedelta(days=1)
    return d == day


def ema(values, n):
    k, out = 2 / (n + 1), [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


closes = [b["close"] for b in bars]
fast, slow = ema(closes, 14), ema(closes, 20)
closed_at = [datetime.fromisoformat(b["at"]) + timedelta(minutes=3) for b in bars]


def cross(i):
    """1 when EMA 14 moves above EMA 20 on candle i, -1 below, else 0."""
    before, now = fast[i - 1] - slow[i - 1], fast[i] - slow[i]
    return 1 if before <= 0 < now else -1 if before >= 0 > now else 0


def first_stop(i, sign):
    seen = bars[max(0, i - 40): i + 1]
    entry, buffer = bars[i]["close"], 0.5 * nse_rules.atr(seen)
    found = [p for _, p in nse_rules.swings(seen, "low" if sign == 1 else "high") if (entry - p) * sign > 0]
    edge = found[-1] if found else (min(b["low"] for b in seen[-5:]) if sign == 1 else max(b["high"] for b in seen[-5:]))
    return edge - sign * buffer


def run(i, sign, mode):
    """(points, exit time, initial risk)."""
    day = closed_at[i].date()
    entry, at = bars[i]["close"], closed_at[i]
    stop = first_stop(i, sign)
    risk = abs(entry - stop)
    target = entry + sign * 2 * risk if mode == "2R target" else None
    next3, last, ended = i + 1, entry, at
    for started, c in by_day[day]:
        if started < at:
            continue
        if started.time() >= SQUARE_OFF:
            break
        ended = started + timedelta(minutes=1)
        last = c.close
        if mode != "reverse":
            if (c.low <= stop) if sign == 1 else (c.high >= stop):
                return (stop - entry) * sign, ended, risk
            if target is not None and ((c.high >= target) if sign == 1 else (c.low <= target)):
                return (target - entry) * sign, ended, risk
        while next3 < len(bars) and closed_at[next3] <= ended:
            if mode in ("reverse", "trail+cross") and cross(next3) == -sign:
                return (bars[next3]["close"] - entry) * sign, closed_at[next3], risk
            if mode in ("trailing", "trail+cross"):
                best = max((x.high for s, x in by_day[day] if at <= s < closed_at[next3]), default=entry) if sign == 1 else \
                    min((x.low for s, x in by_day[day] if at <= s < closed_at[next3]), default=entry)
                if (best - entry) * sign >= risk or (stop - entry) * sign >= 0:
                    seen = bars[max(0, next3 - 40): next3 + 1]
                    buffer = 0.5 * nse_rules.atr(seen)
                    price = bars[next3]["close"]
                    trails = [p - sign * buffer for t, p in nse_rules.swings(seen, "low" if sign == 1 else "high") if t >= at]
                    wanted = (max if sign == 1 else min)([entry, *[p for p in trails if (price - p) * sign > 0]])
                    if (wanted - stop) * sign > 0:
                        stop = wanted
            next3 += 1
    return (last - entry) * sign, ended, risk


def report(label, rows):
    pts = [r["points"] for r in rows]
    if not pts:
        print(f"  {label:12} no trades")
        return
    total = sum(pts)
    peak = run_ = worst = 0.0
    for p in pts:
        run_ += p
        peak = max(peak, run_)
        worst = min(worst, run_ - peak)
    rs = total * LOT * 0.5
    print(f"  {label:12} trades {len(pts):4} win {sum(p > 1 for p in pts):4} cost {sum(-1 <= p <= 1 for p in pts):3} "
          f"loss {sum(p < -1 for p in pts):4} points {total:+8.0f} option_est_rs {rs:+8.0f} per_trade_rs {rs / len(pts):+5.0f} "
          f"netR {sum(r['r'] for r in rows):+6.1f} without_best5 {total - sum(sorted(pts, reverse=True)[:5]):+7.0f} drawdown_pts {worst:+6.0f}")


print("days", len(chosen), chosen[0], "to", chosen[-1], "expiry skipped", sum(expiry(d) for d in chosen))
index = defaultdict(list)
for i in range(30, len(bars)):
    index[closed_at[i].date()].append(i)
with open("/tmp/bt/emaxbn.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow("day entry_time exit_time exit_rule direction entry exit_price points r pnl_option_estimate_rs".split())
    for mode in ("trailing", "trail+cross"):
        rows = []
        for day in chosen:
            if expiry(day):
                continue
            open_until, entries = None, 0
            for i in index[day]:
                sign = cross(i)
                at = closed_at[i]
                if not sign or not FIRST <= at.time() <= LAST_ENTRY or entries >= MAX_PER_DAY:
                    continue
                if open_until is not None and at < open_until:
                    continue
                points, ended, risk = run(i, sign, mode)
                open_until, entries = ended, entries + 1
                rows.append({"day": day, "points": points, "r": points / risk})
                entry = bars[i]["close"]
                w.writerow([day, f"{at:%H:%M}", f"{ended:%H:%M}", mode, "long" if sign == 1 else "short", entry,
                            round(entry + sign * points, 2), round(points, 2), round(points / risk, 2), round(points * LOT * 0.5)])
        print("\nexit:", mode)
        report("all", rows)
        mid = chosen[len(chosen) // 2]
        report("first half", [r for r in rows if r["day"] < mid])
        report("second half", [r for r in rows if r["day"] >= mid])

rows_all = list(csv.DictReader(open("/tmp/bt/emaxbn.csv")))
for mode in ("trailing", "trail+cross"):
    month = defaultdict(float)
    pts = []
    for r in rows_all:
        if r["exit_rule"] == mode:
            month[r["day"][:7]] += float(r["points"])
            pts.append(float(r["points"]))
    print("\nmonthly points,", mode, "- months up", sum(v > 0 for v in month.values()), "of", len(month))
    print("  " + "  ".join(f"{k} {v:+.0f}" for k, v in sorted(month.items())))
    top = sum(sorted(pts, reverse=True)[:20])
    print("  without best 20:", round(sum(pts) - top), " best 20 alone:", round(top))
