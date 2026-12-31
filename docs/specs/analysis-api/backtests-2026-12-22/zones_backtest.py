"""One-off backtest of the NSE watch rules over the last 60 trading days, with the live job's limits. Runs inside the market-data
container so snapshots are built by its own code from candles fetched once; the watcher's nse_rules.py is copied to /tmp/bt.
Writes only /tmp/bt/trades.csv. No database writes, no orders.

    python backtest.py            run
    python backtest.py --check    compare a locally built snapshot with the HTTP one is not possible without the key; prints sizes
"""
import csv
import json
import sys
import time as clock_
import urllib.request
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

sys.path[:0] = ["/tmp/bt", "/app"]
import nse_rules  # noqa: E402  (the watcher's, copied)
from app.config import settings  # noqa: E402
from app.domain.analysis import build_snapshot  # noqa: E402
from app.domain.models import Candle  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
DAYS, TODAY = 60, date(2026, 12, 22)
SYMBOLS = ("NIFTY", "BANKNIFTY")
SQUARE_OFF = time(15, 0)
LOOKBACK = settings.analysis_zone_lookback_days


def get(path):
    for attempt in range(5):
        try:
            return json.load(urllib.request.urlopen("http://localhost:8000" + path, timeout=120))
        except Exception as exc:  # noqa: BLE001 - Dhan throttling clears on its own
            if attempt == 4:
                raise
            print("retrying after", exc, flush=True)
            clock_.sleep(20)


def history(symbol, interval, start, end):
    out, a = {}, start
    while a <= end:
        b = min(a + timedelta(days=29), end)
        for x in get(f"/candles/history?exchange=NSE&symbol={symbol}&interval={interval}&from={a}&to={b}"):
            out[x["timestamp"]] = Candle(**x)
        a = b + timedelta(days=1)
        clock_.sleep(3)
    return [out[k] for k in sorted(out)]


def expiry_days(symbol, days):
    """NIFTY: each week's Tuesday; BANKNIFTY: each month's last Tuesday. On a holiday, the trading day before."""
    traded, out = set(days), set()
    d = days[0]
    while d <= days[-1]:  # a later expiry is not in the data yet
        if d.weekday() == 1 and (symbol == "NIFTY" or (d + timedelta(days=7)).month != d.month):
            e = d
            while e not in traded and e > days[0]:
                e -= timedelta(days=1)
            out.add(e)
        d += timedelta(days=1)
    return out


def recent_swing_target(snapshot, direction, entry, profile=nse_rules.NSE):
    long = direction == "long"
    found = nse_rules.swings(snapshot[profile.bars], "high" if long else "low")
    last = found[-1][1] if found else entry
    ahead = last > entry if long else last < entry
    return nse_rules.next_level(snapshot, direction, last if ahead else entry, profile)


TARGETS = {"current": nse_rules._target, "recent swing": recent_swing_target}
STOPS = ("fixed", "trailing")


def simulate(v, at, bars, snap, trailing):
    """(R, when it closed). Stop and target are checked against each 1min candle, then managed on its close."""
    sign = 1 if v.direction == "long" else -1
    stop, target, risk, last, ended = v.stop, v.target, abs(v.entry - v.stop), v.entry, at
    for c in bars:
        started = datetime.fromisoformat(c.timestamp)
        if started < at:
            continue
        if started.time() >= SQUARE_OFF:
            break
        last, ended = c.close, started + timedelta(minutes=1)
        if (c.low <= stop) if sign == 1 else (c.high >= stop):
            return (stop - v.entry) * sign / risk, ended
        if (c.high >= target) if sign == 1 else (c.low <= target):
            return (target - v.entry) * sign / risk, ended
        if trailing:
            s = snap(ended)
            if s["phase"] is not None and s["candles"]:
                trade = nse_rules.Trade(v.direction, v.entry, v.stop, stop, target, at)
                new_stop, new_target, _ = nse_rules.manage(s, trade)
                stop = new_stop if new_stop is not None else stop
                target = new_target if new_target is not None else target
    return (last - v.entry) * sign / risk, ended


trades = []
with open("/tmp/bt/trades.csv", "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow("symbol day time target_rule stop_rule direction zone_tf entry stop target r closed".split())
    for symbol in SYMBOLS:
        start = TODAY - timedelta(days=DAYS * 2)
        one_min = history(symbol, "1min", start, TODAY)
        daily = [Candle(**x) for x in get(f"/candles/history?exchange=NSE&symbol={symbol}&interval=daily&from={start - timedelta(days=30)}&to={TODAY}")]
        by_day = defaultdict(list)
        for c in one_min:
            by_day[date.fromisoformat(c.timestamp[:10])].append(c)
        full = sorted(d for d, cs in by_day.items() if d.weekday() < 5 and len(cs) >= 300)
        chosen = full[-DAYS:]
        expiries = expiry_days(symbol, full)
        print(symbol, "days", len(chosen), chosen[0], "to", chosen[-1], "expiry days", len(expiries & set(chosen)), flush=True)
        for n, day in enumerate(chosen, 1):
            index = full.index(day)
            window = [c for d in full[max(0, index - LOOKBACK): index + 1] for c in by_day[d]]
            daily_window = [c for c in daily if day - timedelta(days=20) <= date.fromisoformat(c.timestamp[:10]) <= day]
            cache = {}

            def snap(at, window=window, daily_window=daily_window, cache=cache, day=day, expiries=expiries):
                if at not in cache:
                    s = build_snapshot(symbol, at, window, daily_window, {}, None, False, LOOKBACK)
                    s["is_expiry_day"] = day in expiries
                    cache[at] = s
                return cache[at]

            bars = by_day[day]
            state = {(t, s): {"used": {}, "open": None, "entries": 0} for t in TARGETS for s in STOPS}
            at = datetime.combine(day, time(9, 17), tzinfo=IST)
            while at.time() <= nse_rules.ENTRY_UNTIL:
                s = snap(at)
                for (rule, stop_rule), st in state.items():
                    nse_rules._target = TARGETS[rule]
                    open_ = st["open"] if st["open"] and at <= st["open"][1] else None
                    v = nse_rules.evaluate(s, nse_rules.History(
                        st["used"], frozenset([open_[0]]) if open_ else frozenset(), 1 if open_ else 0, st["entries"]), 1)
                    if v.zone is None:
                        continue
                    st["used"].setdefault(v.zone, set()).add(v.test_number)
                    if v.verdict != "setup":
                        continue
                    r, ended = simulate(v, at, bars, snap, stop_rule == "trailing")
                    st["open"], st["entries"] = (v.zone, ended), st["entries"] + 1
                    row = [symbol, day, f"{at:%H:%M}", rule, stop_rule, v.direction, v.zone.tf, v.entry, v.stop, v.target,
                           round(r, 3), f"{ended:%H:%M}"]
                    writer.writerow(row)
                    trades.append((symbol, day, rule, stop_rule, r, abs(v.entry - v.stop)))
                at += timedelta(minutes=1)
            f.flush()
            if n % 5 == 0:
                print(f"{symbol} {n}/{len(chosen)} days done at {datetime.now(IST):%H:%M}", flush=True)


def report(label, rows):
    r = [x[4] for x in rows]
    if not r:
        print(f"  {label:36} no trades")
        return
    run = peak = worst = 0.0
    for x in sorted(rows, key=lambda x: x[1]):
        run += x[4]
        peak = max(peak, run)
        worst = min(worst, run - peak)
    days = defaultdict(float)
    for x in rows:
        days[x[1]] += x[4]
    top = sum(sorted(r, reverse=True)[:5])
    stops = sorted(x[5] for x in rows)
    print(f"  {label:36} trades {len(r):4}  win {sum(x > 0.1 for x in r):4}  cost {sum(-0.1 <= x <= 0.1 for x in r):4}  "
          f"loss {sum(x < -0.1 for x in r):4}  net {sum(r):+7.1f}R  avg {sum(r) / len(r):+.2f}R  without best 5 {sum(r) - top:+7.1f}R  "
          f"worst drawdown {worst:+.1f}R  up days {sum(v > 0 for v in days.values())}/{len(days)}  median stop {stops[len(stops) // 2]:.1f}")


for rule in TARGETS:
    for stop_rule in STOPS:
        rows = [t for t in trades if t[2] == rule and t[3] == stop_rule]
        print(f"\n{rule} target, {stop_rule} stop")
        report("both", rows)
        for symbol in SYMBOLS:
            report(symbol, [t for t in rows if t[0] == symbol])
        ordered = sorted({t[1] for t in rows})
        mid = ordered[len(ordered) // 2] if ordered else None
        report("first half", [t for t in rows if t[1] < mid])
        report("second half", [t for t in rows if t[1] >= mid])
print("FINISHED", flush=True)
