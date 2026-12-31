"""15min SuperTrend(10, 3) on CRUDEOILM, points on the future. Uses the candles cached by crude_reversal.py (/tmp/crude5.json)."""
import json
from datetime import datetime, timedelta

COST = 4.0  # assumed points per round trip
raw = json.load(open("/tmp/crude5.json"))
q = []
for x in raw:
    at = datetime.fromisoformat(x["timestamp"])
    key = at.replace(minute=at.minute // 15 * 15, second=0)
    o, h, l, c = (float(x[k]) for k in ("open", "high", "low", "close"))
    if q and q[-1][0] == key:
        b = q[-1]
        b[2], b[3], b[4] = max(b[2], h), min(b[3], l), c
    else:
        q.append([key, o, h, l, c])
n = len(q)


def supertrend(period=10, mult=3.0):
    """Direction (1 up, -1 down) and the band line at each closed candle."""
    atr = upper = lower = 0.0
    d, out = 1, []
    for i, (_, o, h, l, c) in enumerate(q):
        pc = q[i - 1][4] if i else c
        tr = max(h - l, abs(h - pc), abs(l - pc))
        atr = tr if not i else (atr * (period - 1) + tr) / period
        mid = (h + l) / 2
        up, lo = mid + mult * atr, mid - mult * atr
        upper = up if not i or up < upper or pc > upper else upper
        lower = lo if not i or lo > lower or pc < lower else lower
        if d == 1 and c < lower:
            d = -1
        elif d == -1 and c > upper:
            d = 1
        out.append((d, lower if d == 1 else upper))
    return out


st = supertrend()


def run(intraday):
    """Enter on a flip's close; leave on the opposite flip (and at 22:45 when intraday)."""
    trades, pos = [], None
    for i in range(130, n):
        at, c = q[i][0] + timedelta(minutes=15), q[i][4]
        d = st[i][0]
        flipped = d != st[i - 1][0]
        late = (at.hour, at.minute) >= (22, 45) or (i + 1 < n and q[i + 1][0].date() != q[i][0].date())
        if pos and (flipped or (intraday and late)):
            sign, entry, day = pos
            pts = (c - entry) * sign
            trades.append((day, sign, pts - COST, pts))
            pos = None
        if not pos and flipped and (not intraday or (not late and (at.hour, at.minute) <= (22, 30))):
            pos = (d, c, q[i][0].date())
    return trades


def line(name, tr):
    if not tr:
        return f"{name:34} no trades"
    net = sum(x[2] for x in tr)
    best5 = sum(sorted((x[2] for x in tr), reverse=True)[:5])
    eq = peak = dd = 0
    for x in tr:
        eq += x[2]
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return (f"{name:34} n={len(tr):3} win={sum(x[2] > 0 for x in tr) / len(tr):4.0%} gross={sum(x[3] for x in tr):6.0f} "
            f"net={net:6.0f} without_best5={net - best5:6.0f} max_drawdown={dd:5.0f}")


days = sorted({b[0].date() for b in q[130:]})
mid = days[len(days) // 2]
print(f"{n} 15min candles; {len(days)} days from {days[0]} to {days[-1]}; cost {COST} pts")
for name, intraday in (("intraday, flat by 22:45", True), ("held until the opposite flip", False)):
    tr = run(intraday)
    print(line(name, tr))
    print(line("    first half", [x for x in tr if x[0] < mid]))
    print(line("    second half", [x for x in tr if x[0] >= mid]))
    print(line("    longs", [x for x in tr if x[1] == 1]))
    print(line("    shorts", [x for x in tr if x[1] == -1]))
today = [i for i in range(n) if q[i][0].date() == days[-1]]
print("today: direction", st[today[-1]][0], "line", round(st[today[-1]][1]), "close", q[today[-1]][4])
for i in range(today[0] - 40, n):
    if st[i][0] != st[i - 1][0]:
        print("  flip", "up" if st[i][0] == 1 else "down", q[i][0].strftime("%d %b %H:%M"), q[i][4])
