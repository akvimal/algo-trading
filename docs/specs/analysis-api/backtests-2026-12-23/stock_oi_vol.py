"""The volatility check on stock_oi_test.py: distances measured in each stock's own 20-day daily deviation times sqrt(days), and
each signal compared with ALL stocks' rate on the same day. Same inputs; run from /tmp/sbt beside stock_oi_test.py."""
import math, statistics as S

ns = {}
src = open("/tmp/sbt/stock_oi_test.py").read().split("\ndef base(")[0]
exec(src.split('print(f"{len(')[0], ns)
px, rows, HOLDS = ns["px"], ns["rows"], ns["HOLDS"]

vol, z = {}, {n: {} for n in HOLDS}  # z: day -> {symbol: move in that stock's own deviations}
for sym, bars in px.items():
    rets = [0.0] + [bars[i][2] / bars[i - 1][2] - 1 for i in range(1, len(bars))]
    for i in range(22, len(bars) - 1):
        w = [r for r in rets[i - 19: i + 1] if abs(r) < 0.25]
        sd = S.pstdev(w) if len(w) > 15 else 0
        entry = bars[i + 1][1]
        if not sd or entry <= 0:
            continue
        day = bars[i][0]
        vol.setdefault(day, {})[sym] = sd
        for n in HOLDS:
            if i + n < len(bars):
                m = bars[i + n][2] / entry - 1
                if abs(m) < 0.4:
                    z[n].setdefault(day, {})[sym] = m / (sd * math.sqrt(n))
fno = {r[1] for r in rows}
for n in HOLDS:
    for day in z[n]:
        z[n][day] = {s: v for s, v in z[n][day].items() if s in fno}

share = {}  # (n, day, sign, k) -> share of all F&O stocks that day not more than k deviations against


def any_stock(n, day, sign, k):
    key = (n, day, sign, k)
    if key not in share:
        v = z[n][day].values()
        share[key] = sum(x * sign > -k for x in v) / len(v)
    return share[key]


days = sorted({r[0] for r in rows})
mid = days[len(days) // 2]
rank = [sum(x < vol[r[0]][r[1]] for s, x in vol[r[0]].items() if s in fno) / max(1, sum(s in fno for s in vol[r[0]]))
        for r in rows if r[1] in vol.get(r[0], {}) and r[3] >= 1 and r[2] == -1]
print(f"volatility rank of the short build-up picks among that day's stocks (0.50 = typical): mean {S.fmean(rank):.2f}")
for sign, label in ((-1, "SHORT build-up"), (1, "LONG build-up")):
    for two in (False, True):
        print(f"\n{label}, unusual OI{', 2 days' if two else ''}: share not k deviations against (any stock, same day)")
        for n in HOLDS:
            for k in (0.0, 0.5, 1.0):
                sel = [(r[0], (z[n][r[0]][r[1]] * sign > -k) - any_stock(n, r[0], sign, k)) for r in rows
                       if r[2] == sign and r[3] >= 1 and (r[4] or not two) and r[1] in z[n].get(r[0], {})]
                by_day = {}
                for d_, e in sel:
                    by_day.setdefault(d_, []).append(e)
                daily = [S.fmean(v) for v in by_day.values()]
                t = S.fmean(daily) / (S.stdev(daily) / math.sqrt(len(daily) / n))
                hit = S.fmean([(z[n][r[0]][r[1]] * sign > -k) for r in rows
                               if r[2] == sign and r[3] >= 1 and (r[4] or not two) and r[1] in z[n].get(r[0], {})])
                edge = S.fmean([e for _, e in sel])
                halves = [S.fmean([e for d_, e in sel if (d_ < mid) == first]) for first in (True, False)]
                print(f"  {n:2}d k={k:.1f} n={len(sel):5} picks={hit:5.1%} any={hit - edge:5.1%} edge={edge * 100:+5.1f} pts "
                      f"halves={halves[0] * 100:+.1f}/{halves[1] * 100:+.1f} t={t:+.1f}")
