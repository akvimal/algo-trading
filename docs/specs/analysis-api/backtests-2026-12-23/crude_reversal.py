"""Price-only test of the trend reversal rules on CRUDEOILM 5min candles. Runs inside market-data-backend; places nothing."""
import json, os, sys, time, urllib.request
from datetime import date, datetime, timedelta

sys.path.insert(0, ".")
from app.domain.models import Candle
from app.domain.order_blocks import detect_order_blocks

SYM, TODAY, CACHE = "CRUDEOILM-19Jan2027-FUT", date(2026, 12, 23), "/tmp/crude5.json"
COST = 4.0  # assumed points per round trip (charges + slippage)


def fetch():
    if os.path.exists(CACHE):
        return json.load(open(CACHE))
    seen, end, empty = {}, TODAY, 0
    while empty < 2 and end > TODAY - timedelta(days=200):
        url = (f"http://localhost:8000/candles/history?exchange=MCX&symbol={SYM}&interval=5min"
               f"&from={end - timedelta(days=6)}&to={end}")
        got = json.load(urllib.request.urlopen(url, timeout=90))
        empty = 0 if got else empty + 1
        for c in got:
            seen[c["timestamp"]] = c
        end -= timedelta(days=7)
        time.sleep(2.5)
    out = [seen[k] for k in sorted(seen)]
    json.dump(out, open(CACHE, "w"))
    return out


def ema(v, n):
    k, out = 2 / (n + 1), [v[0]]
    for x in v[1:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


raw = fetch()
t = [datetime.fromisoformat(c["timestamp"]) for c in raw]
o, h, l, c = ([float(x[k]) for x in raw] for k in ("open", "high", "low", "close"))
n = len(raw)

# 15min candles built from the 5min ones
q, qi = [], {}
for i in range(n):
    key = t[i].replace(minute=t[i].minute // 15 * 15, second=0)
    if key not in qi:
        qi[key] = len(q)
        q.append([key, o[i], h[i], l[i], c[i]])
    else:
        b = q[qi[key]]
        b[2], b[3], b[4] = max(b[2], h[i]), min(b[3], l[i]), c[i]
q15 = [Candle(exchange="MCX", symbol=SYM, interval="15min", open=b[1], high=b[2], low=b[3], close=b[4],
              timestamp=b[0].isoformat(), volume=0, provider="x") for b in q]
qend = [b[0] + timedelta(minutes=15) for b in q]
f5, s5 = ema(c, 14), ema(c, 20)
f15, s15 = ema([b[4] for b in q], 14), ema([b[4] for b in q], 20)
atr = [0.0] * n
for i in range(n):
    w = range(max(1, i - 13), i + 1)
    atr[i] = sum(max(h[j] - l[j], abs(h[j] - c[j - 1]), abs(l[j] - c[j - 1])) for j in w) / max(1, len(w))


def closed15(at):
    lo, hi = 0, len(qend)
    while lo < hi:
        m = (lo + hi) // 2
        lo, hi = (m + 1, hi) if qend[m] <= at else (lo, m)
    return lo - 1


cache = {}


def zones(k):
    if k not in cache:
        cache[k] = detect_order_blocks(q15[max(0, k - 299): k + 1], keep_breakers=True, max_zones=12)
    return cache[k]


def swing_break(i, sign):
    """Close beyond the last confirmed 3-bar swing high (long) or low (short), for the first time."""
    for p in range(i - 4, max(3, i - 60), -1):
        arr = h if sign == 1 else l
        level = arr[p]
        if all((level - arr[j]) * sign > 0 for j in range(p - 3, p + 4) if j != p):
            return (c[i] - level) * sign > 0 and (c[i - 1] - level) * sign <= 0
    return False


def signals(use_zone, target_mode):
    out = []
    for i in range(400, n):
        close_at = t[i] + timedelta(minutes=5)
        if not (9, 15) <= (close_at.hour, close_at.minute) <= (22, 30):
            continue
        k = closed15(close_at)
        for sign in (1, -1):
            if (f15[k] - s15[k]) * sign >= 0:  # long needs a 15min downtrend, short an uptrend
                continue
            crossed = (f5[i - 1] - s5[i - 1]) * sign <= 0 < (f5[i] - s5[i]) * sign
            if not (crossed or swing_break(i, sign)):
                continue
            if t[i - 11].date() != t[i].date() and use_zone:
                pass
            extreme = min(l[i - 11: i + 1]) if sign == 1 else max(h[i - 11: i + 1])
            if use_zone:
                want = "demand" if sign == 1 else "supply"
                before = zones(closed15(t[i - 11]))  # zones that existed before the touch window
                if not any(z.kind == want and (z.proximal - extreme) * sign >= 0 and (extreme - z.distal) * sign >= 0
                           for z in before):
                    continue
            entry = c[i]
            stop = extreme - sign * 0.5 * atr[i]
            risk = (entry - stop) * sign
            if risk <= 0:
                continue
            target = entry + sign * 2 * risk
            if target_mode == "zone":
                against = "supply" if sign == 1 else "demand"
                ahead = [z.proximal for z in zones(k) if z.kind == against and (z.proximal - entry) * sign > 0]
                if ahead:
                    target = min(ahead) if sign == 1 else max(ahead)
                if (target - entry) * sign < 2 * risk:
                    continue
            out.append((i, sign, entry, stop, target, risk))
    return out


def run(sig, trailing=False):
    trades, free = [], 0
    for i, sign, entry, stop, target, risk in sig:
        if i < free:
            continue
        cur, best, out, j = stop, entry, None, i + 1
        while j < n and t[j].date() == t[i].date():
            worst = l[j] if sign == 1 else h[j]
            if (worst - cur) * sign <= 0:
                out = cur if (o[j] - cur) * sign > 0 else o[j]
                break
            fav = h[j] if sign == 1 else l[j]
            if not trailing and (fav - target) * sign >= 0:
                out = target
                break
            if trailing:
                best = max(best, fav) if sign == 1 else min(best, fav)
                if (best - entry) * sign >= risk:
                    low = min(l[j - 6: j + 1]) if sign == 1 else max(h[j - 6: j + 1])
                    for wanted in (entry, low - sign * 0.5 * atr[j]):
                        if (wanted - cur) * sign > 0 and (c[j] - wanted) * sign > 0:
                            cur = wanted
            if (t[j].hour, t[j].minute) >= (22, 45):
                out = c[j]
                break
            j += 1
        if out is None:
            j = min(j, n - 1) if t[min(j, n - 1)].date() == t[i].date() else j - 1
            out = c[j]
        pts = (out - entry) * sign
        trades.append(dict(day=t[i].date(), sign=sign, pts=pts, net=pts - COST, r=(pts - COST) / risk, risk=risk))
        free = j + 1
    return trades


def line(name, tr):
    if not tr:
        return f"{name:44} no trades"
    net = sum(x["net"] for x in tr)
    wins = sum(x["net"] > 0 for x in tr)
    best5 = sum(sorted((x["net"] for x in tr), reverse=True)[:5])
    return (f"{name:44} n={len(tr):3} win={wins / len(tr):4.0%} gross={sum(x['pts'] for x in tr):7.0f} net={net:7.0f} "
            f"R/trade={sum(x['r'] for x in tr) / len(tr):+.2f} without_best5={net - best5:7.0f} "
            f"medrisk={sorted(x['risk'] for x in tr)[len(tr) // 2]:.0f}")


days = sorted({x.date() for x in t[400:]})
mid = days[len(days) // 2]
print(f"{SYM}: {n} 5min candles, {t[0].date()} to {t[-1].date()}; tested {len(days)} days from {days[0]}; cost {COST} pts")
for name, args, trail in [
    ("A rules: zone, target next zone, RR>=2", (True, "zone"), False),
    ("B zone, fixed 2R target", (True, "2r"), False),
    ("C zone, trailing stop", (True, "2r"), True),
    ("D NO zone, fixed 2R target", (False, "2r"), False),
    ("E NO zone, trailing stop", (False, "2r"), True),
]:
    tr = run(signals(*args), trail)
    print(line(name, tr))
    print(line("    first half", [x for x in tr if x["day"] < mid]))
    print(line("    second half", [x for x in tr if x["day"] >= mid]))
    print(line("    longs", [x for x in tr if x["sign"] == 1]))
    print(line("    shorts", [x for x in tr if x["sign"] == -1]))
