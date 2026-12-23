"""RSI(14) 70/30 and CCI(20) +100/-100 breakouts on CRUDEOILM, points on the future. Uses the candles cached by
crude_reversal.py (/tmp/crude5.json)."""
import json
from datetime import datetime, timedelta

COST = 4.0  # assumed points per round trip
raw = json.load(open("/tmp/crude5.json"))


def bars(minutes):
    q = []
    for x in raw:
        at = datetime.fromisoformat(x["timestamp"])
        key = at.replace(minute=at.minute // minutes * minutes, second=0)
        o, h, l, c = (float(x[k]) for k in ("open", "high", "low", "close"))
        if q and q[-1][0] == key:
            b = q[-1]
            b[2], b[3], b[4] = max(b[2], h), min(b[3], l), c
        else:
            q.append([key, o, h, l, c])
    return q


def rsi(q, n=14):
    out, up, dn = [50.0], 0.0, 0.0
    for i in range(1, len(q)):
        ch = q[i][4] - q[i - 1][4]
        k = min(i, n)
        up, dn = (up * (k - 1) + max(ch, 0)) / k, (dn * (k - 1) + max(-ch, 0)) / k
        out.append(100 * up / (up + dn) if up + dn else 50.0)
    return out


def cci(q, n=20):
    tp, out = [(b[2] + b[3] + b[4]) / 3 for b in q], []
    for i in range(len(q)):
        w = tp[max(0, i - n + 1): i + 1]
        m = sum(w) / len(w)
        md = sum(abs(x - m) for x in w) / len(w)
        out.append((tp[i] - m) / (0.015 * md) if md else 0.0)
    return out


def run(minutes, v, high, low, mid, exit_on):
    """Enter when the indicator crosses out of the band. Exit: back through the middle, or a 3 ATR trailing stop."""
    q = bars(minutes)
    atr, a = [], 0.0
    for i, b in enumerate(q):
        pc = q[i - 1][4] if i else b[4]
        tr = max(b[2] - b[3], abs(b[2] - pc), abs(b[3] - pc))
        a = tr if not i else (a * 13 + tr) / 14
        atr.append(a)
    trades, pos = [], None
    for i in range(130, len(q)):
        at, c = q[i][0] + timedelta(minutes=minutes), q[i][4]
        late = (at.hour, at.minute) >= (22, 45) or (i + 1 < len(q) and q[i + 1][0].date() != q[i][0].date())
        if pos:
            sign, entry, day, stop = pos
            out = None
            if exit_on == "trail":
                if (q[i][3 if sign == 1 else 2] - stop) * sign <= 0:
                    out = stop if (q[i][1] - stop) * sign > 0 else q[i][1]
            elif (v[i] - mid) * sign < 0:
                out = c
            if out is None and late:
                out = c
            if out is not None:
                trades.append((day, sign, (out - entry) * sign - COST, (out - entry) * sign))
                pos = None
            else:
                wanted = c - sign * 3 * atr[i]
                pos = (sign, entry, day, max(stop, wanted) if sign == 1 else min(stop, wanted))
                continue
        if late or (at.hour, at.minute) > (22, 30):
            continue
        sign = 1 if v[i - 1] <= high < v[i] else -1 if v[i - 1] >= low > v[i] else 0
        if sign:
            pos = (sign, c, q[i][0].date(), c - sign * 3 * atr[i])
    return trades


def line(name, tr):
    net = sum(x[2] for x in tr)
    best5 = sum(sorted((x[2] for x in tr), reverse=True)[:5])
    return (f"{name:40} n={len(tr):4} win={sum(x[2] > 0 for x in tr) / max(1, len(tr)):4.0%} gross={sum(x[3] for x in tr):6.0f} "
            f"net={net:6.0f} without_best5={net - best5:6.0f}")


days = sorted({b[0].date() for b in bars(15)[130:]})
half = days[len(days) // 2]
start = days[0]
print(f"{len(days)} days from {days[0]} to {days[-1]}; cost {COST} pts")
for label, fn, high, low, mid in (("RSI 70/30", rsi, 70, 30, 50), ("CCI +100/-100", cci, 100, -100, 0)):
    for minutes in (5, 15):
        v = fn(bars(minutes))
        for exit_on, how in (("mid", "exit at middle"), ("trail", "trailing stop")):
            tr = [x for x in run(minutes, v, high, low, mid, exit_on) if x[0] >= start]
            print(line(f"{label} {minutes}min, {how}", tr))
            print(line("    first half", [x for x in tr if x[0] < half]))
            print(line("    second half", [x for x in tr if x[0] >= half]))
