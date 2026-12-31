"""Every CRUDEOILM entry tried on 2026-12-23 with the app's own stop and trailing (watcher ema_rules.first_stop / trail).
Needs in /tmp/sbt: crude_reversal.py, crude_supertrend.py, crude_momentum.py, the watcher's ema_rules.py and nse_rules.py with
their `app` imports replaced (see README); and /tmp/crude5.json cached by crude_reversal.py."""
import sys
from datetime import timedelta

sys.path[:0] = ["/tmp/sbt"]
import ema_rules as R


def load(name):
    """The script's signal code, without its own exits and printing."""
    ns = {}
    exec(open(f"/tmp/sbt/{name}").read().split("\ndef run(")[0], ns)
    return ns


rev, sup, mom = load("crude_reversal.py"), load("crude_supertrend.py"), load("crude_momentum.py")
COST = 4.0


def as_bars(q):
    return [dict(at=b[0].isoformat(), t=b[0], open=b[1], high=b[2], low=b[3], close=b[4]) for b in q]


B = {m: as_bars(mom["bars"](m)) for m in (5, 15)}
start = sorted({b["t"].date() for b in B[15][130:]})[0]


def simulate(minutes, signals):
    """signals: {bar index: +1 or -1}. One trade at a time, 4 a day, entries 09:15-22:30, flat at 22:50."""
    bars, step = B[minutes], timedelta(minutes=minutes)
    trades, t, count = [], None, {}
    for i in range(130, len(bars)):
        b, closed = bars[i], bars[i]["t"] + step
        day, seen = b["t"].date(), bars[max(0, i - 300): i + 1]
        if t:
            s, out = t["sign"], None
            if ((b["low"] if s == 1 else b["high"]) - t["stop"]) * s <= 0:
                out = t["stop"] if (b["open"] - t["stop"]) * s > 0 else b["open"]
            elif (closed.hour, closed.minute) >= (22, 50) or i + 1 == len(bars) or bars[i + 1]["t"].date() != day:
                out = b["close"]
            else:
                new = R.trail(seen, t["dir"], t["entry"], t["first"], t["stop"], t["since"])
                if new is not None:
                    t["stop"] = new
            if out is not None:
                pts = (out - t["entry"]) * s
                trades.append((day, s, pts - COST, pts))
                t = None
        sign = signals.get(i)
        if t or not sign or day < start or count.get(day, 0) >= 4 or not (9, 15) <= (closed.hour, closed.minute) <= (22, 30):
            continue
        direction = "long" if sign == 1 else "short"
        stop = R.first_stop(seen, direction)
        if (b["close"] - stop) * sign <= 0:
            continue
        t = dict(sign=sign, dir=direction, entry=b["close"], first=stop, stop=stop, since=closed)
        count[day] = count.get(day, 0) + 1
    return trades


def crosses(v, high, low):
    return {i: 1 if v[i - 1] <= high < v[i] else -1 for i in range(1, len(v))
            if v[i - 1] <= high < v[i] or v[i - 1] >= low > v[i]}


def ema_signals(minutes):
    closes = [b["close"] for b in B[minutes]]
    diff = [f - s for f, s in zip(R.ema(closes, 14), R.ema(closes, 20))]
    return {i: 1 if diff[i - 1] <= 0 < diff[i] else -1 for i in range(1, len(diff))
            if diff[i - 1] <= 0 < diff[i] or diff[i - 1] >= 0 > diff[i]}


def reversal(use_zone):
    return {x[0]: x[1] for x in rev["signals"](use_zone, "2r")}


st = sup["st"]
entries = [
    ("EMA 14/20 5min (running now)", 5, ema_signals(5)),
    ("EMA 14/20 15min", 15, ema_signals(15)),
    ("Reversal with zone 5min", 5, reversal(True)),
    ("Reversal no zone 5min", 5, reversal(False)),
    ("SuperTrend flip 15min", 15, {i: st[i][0] for i in range(1, len(st)) if st[i][0] != st[i - 1][0]}),
    ("RSI 70/30 5min", 5, crosses(mom["rsi"](mom["bars"](5)), 70, 30)),
    ("RSI 70/30 15min", 15, crosses(mom["rsi"](mom["bars"](15)), 70, 30)),
    ("CCI +100/-100 5min", 5, crosses(mom["cci"](mom["bars"](5)), 100, -100)),
    ("CCI +100/-100 15min", 15, crosses(mom["cci"](mom["bars"](15)), 100, -100)),
]
days = sorted({b["t"].date() for b in B[15] if b["t"].date() >= start})
mid = days[len(days) // 2]
print(f"{len(days)} days from {days[0]} to {days[-1]}; cost {COST} pts")
print(f"{'entry':30} {'n':>4} {'win':>4} {'gross':>7} {'net':>7} {'1st half':>8} {'2nd half':>8} {'no best5':>8} {'longs':>7} {'shorts':>7}")
for name, minutes, sig in entries:
    tr = simulate(minutes, sig)
    net = sum(x[2] for x in tr)
    part = lambda keep: sum(x[2] for x in tr if keep(x))
    best5 = sum(sorted((x[2] for x in tr), reverse=True)[:5])
    print(f"{name:30} {len(tr):4} {sum(x[2] > 0 for x in tr) / max(1, len(tr)):4.0%} {sum(x[3] for x in tr):7.0f} {net:7.0f} "
          f"{part(lambda x: x[0] < mid):8.0f} {part(lambda x: x[0] >= mid):8.0f} {net - best5:8.0f} "
          f"{part(lambda x: x[1] == 1):7.0f} {part(lambda x: x[1] == -1):7.0f}")
