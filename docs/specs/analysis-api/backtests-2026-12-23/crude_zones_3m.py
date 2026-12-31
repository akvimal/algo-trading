"""3min entries at a 3min zone inside a 15min zone, app trailing stop, CRUDEOILM. Runs inside market-data-backend with
ema_rules.py and nse_rules.py in /tmp/sbt (see README). Places nothing."""
import json, os, sys, time, urllib.request
from datetime import date, datetime, timedelta

sys.path[:0] = ["/tmp/sbt", "/app", "."]
import ema_rules as R
from app.domain.models import Candle
from app.domain.order_blocks import detect_order_blocks

SYM, TODAY, CACHE, COST = "CRUDEOILM-19Jan2027-FUT", date(2026, 12, 23), "/tmp/crude3.json", 4.0
if not os.path.exists(CACHE):
    seen, end, empty = {}, TODAY, 0
    while empty < 2 and end > TODAY - timedelta(days=200):
        got = json.load(urllib.request.urlopen(f"http://localhost:8000/candles/history?exchange=MCX&symbol={SYM}"
                                               f"&interval=3min&from={end - timedelta(days=6)}&to={end}", timeout=90))
        empty = 0 if got else empty + 1
        seen.update({c["timestamp"]: c for c in got})
        end -= timedelta(days=7)
        time.sleep(2.5)
    json.dump([seen[k] for k in sorted(seen)], open(CACHE, "w"))

B = [dict(at=x["timestamp"], t=datetime.fromisoformat(x["timestamp"]), **{k: float(x[k]) for k in ("open", "high", "low", "close")})
     for x in json.load(open(CACHE))]
n = len(B)
Q = []
for b in B:
    key = b["t"].replace(minute=b["t"].minute // 15 * 15, second=0)
    if Q and Q[-1]["t"] == key:
        q = Q[-1]
        q["high"], q["low"], q["close"] = max(q["high"], b["high"]), min(q["low"], b["low"]), b["close"]
    else:
        Q.append(dict(b, t=key, at=key.isoformat()))


def candle(b, interval):
    return Candle(exchange="MCX", symbol=SYM, interval=interval, open=b["open"], high=b["high"], low=b["low"], close=b["close"],
                  timestamp=b["at"], volume=0, provider="x")


C3, C15 = [candle(b, "3min") for b in B], [candle(b, "15min") for b in Q]
ends = [q["t"] + timedelta(minutes=15) for q in Q]
closes = [q["close"] for q in Q]
fast, slow = R.ema(closes, 14), R.ema(closes, 20)
atr = [0.0] * n
for i in range(1, n):
    w = range(max(1, i - 13), i + 1)
    atr[i] = sum(max(B[j]["high"] - B[j]["low"], abs(B[j]["high"] - B[j - 1]["close"]), abs(B[j]["low"] - B[j - 1]["close"]))
                 for j in w) / len(w)


def closed15(at):
    lo, hi = 0, len(ends)
    while lo < hi:
        m = (lo + hi) // 2
        lo, hi = (m + 1, hi) if ends[m] <= at else (lo, m)
    return lo - 1


cache = {}


def zones(series, k):
    key = (id(series), k)
    if key not in cache:
        cache[key] = detect_order_blocks(series[max(0, k - 299): k + 1], keep_breakers=True, max_zones=12)
    return cache[key]


def signal(i, use3, with_trend):
    """(sign, stop) when bar i rejects a zone. Zones are those that existed before the last three bars."""
    b = B[i]
    k = closed15(B[i - 2]["t"])
    for sign in (1, -1):
        if (b["close"] - b["open"]) * sign <= 0:
            continue
        if with_trend and (fast[k] - slow[k]) * sign <= 0:
            continue
        want = "demand" if sign == 1 else "supply"
        extreme = min(x["low"] for x in B[i - 2: i + 1]) if sign == 1 else max(x["high"] for x in B[i - 2: i + 1])

        def rejected(z):
            return (z.proximal - extreme) * sign >= 0 and (extreme - z.distal) * sign >= 0 and (b["close"] - z.proximal) * sign > 0

        big = [z for z in zones(C15, k) if z.kind == want]
        if not use3:
            hit = [z for z in big if rejected(z)]
        else:
            big = [z for z in big if (z.proximal - extreme) * sign >= 0 and (extreme - z.distal) * sign >= 0]
            if not big:
                continue
            hit = [s for s in zones(C3, i - 3) if s.kind == want and rejected(s)
                   and any(min(s.proximal, s.distal) <= max(z.proximal, z.distal) and
                           max(s.proximal, s.distal) >= min(z.proximal, z.distal) for z in big)]
        if not hit:
            continue
        edge = min([extreme] + [z.distal for z in hit]) if sign == 1 else max([extreme] + [z.distal for z in hit])
        return sign, round(edge - sign * 0.5 * atr[i], 2)
    return None


def run(use3, with_trend):
    trades, t, count = [], None, {}
    for i in range(700, n):
        b, closed, day = B[i], B[i]["t"] + timedelta(minutes=3), B[i]["t"].date()
        if t:
            s, out = t["sign"], None
            if ((b["low"] if s == 1 else b["high"]) - t["stop"]) * s <= 0:
                out = t["stop"] if (b["open"] - t["stop"]) * s > 0 else b["open"]
            elif (closed.hour, closed.minute) >= (22, 50) or i + 1 == n or B[i + 1]["t"].date() != day:
                out = b["close"]
            else:
                new = R.trail(B[max(0, i - 500): i + 1], t["dir"], t["entry"], t["first"], t["stop"], t["since"])
                if new is not None:
                    t["stop"] = new
            if out is None:
                continue
            pts = (out - t["entry"]) * s
            trades.append((day, s, pts - COST, pts, t["risk"]))
            t = None
        if count.get(day, 0) >= 4 or not (9, 15) <= (closed.hour, closed.minute) <= (22, 30):
            continue
        found = signal(i, use3, with_trend)
        if found and (b["close"] - found[1]) * found[0] > 0:
            sign, stop = found
            t = dict(sign=sign, dir="long" if sign == 1 else "short", entry=b["close"], first=stop, stop=stop, since=closed,
                     risk=abs(b["close"] - stop))
            count[day] = count.get(day, 0) + 1
    return trades


days = sorted({b["t"].date() for b in B[700:]})
mid = days[len(days) // 2]
print(f"{n} 3min candles; {len(days)} days from {days[0]} to {days[-1]}; cost {COST} pts")
for name, use3, trend in (("3m zone inside 15m zone", True, False), ("same, 15m trend agreeing", True, True),
                          ("15m zone only", False, False), ("15m zone only, trend agreeing", False, True)):
    tr = run(use3, trend)
    net = sum(x[2] for x in tr)
    part = lambda keep: sum(x[2] for x in tr if keep(x))
    best5 = sum(sorted((x[2] for x in tr), reverse=True)[:5])
    print(f"{name:32} n={len(tr):4} win={sum(x[2] > 0 for x in tr) / max(1, len(tr)):4.0%} gross={sum(x[3] for x in tr):6.0f} "
          f"net={net:6.0f} halves={part(lambda x: x[0] < mid):6.0f}/{part(lambda x: x[0] >= mid):6.0f} no_best5={net - best5:6.0f} "
          f"longs={part(lambda x: x[1] == 1):6.0f} shorts={part(lambda x: x[1] == -1):6.0f} "
          f"medrisk={sorted(x[4] for x in tr)[len(tr) // 2] if tr else 0:.0f}")
    if use3 and not trend:
        for x in tr:
            if x[0] == days[-1]:
                print("    today:", "long" if x[1] == 1 else "short", "points", round(x[3]))
