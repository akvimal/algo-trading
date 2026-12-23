"""Two days running in the same price direction, by what OI did each day. Volatility-scaled, compared with all F&O stocks on the
same day, expiry days left out. Same inputs as stock_oi_test.py.
  down day: short build-up (OI up) or long unwinding (OI down);  up day: long build-up (OI up) or short covering (OI down)."""
import math, statistics as S

ns = {}
exec(open("/tmp/sbt/stock_oi_test.py").read().split("\nHOLDS, BREACH")[0], ns)
total, px = ns["total"], ns["px"]
HOLDS = (5, 10, 15)

data = {}  # sym -> {i: (price change, OI change, deviation)}
for sym, series in total.items():
    bars = px.get(sym)
    if not bars or len(bars) < 60:
        continue
    for i in range(22, len(bars)):
        a, b = series.get(bars[i - 1][0]), series.get(bars[i][0])
        if not (a and b and a[0] > 0 and b[0] > 0):
            continue
        rets = [bars[j][2] / bars[j - 1][2] - 1 for j in range(i - 19, i + 1)]
        sd = S.pstdev([r for r in rets if abs(r) < 0.25])
        if sd and abs(rets[-1]) < 0.25:
            data.setdefault(sym, {})[i] = (rets[-1], b[0] / a[0] - 1, sd)

# Expiry: the typical stock's total OI falls sharply. Drop that day and the one either side.
by_day = {}
for sym, days_ in data.items():
    for i, (_, oc, _) in days_.items():
        by_day.setdefault(px[sym][i][0], []).append(oc)
calendar = sorted(by_day)
drop = {j for j, d_ in enumerate(calendar) if S.median(by_day[d_]) < -0.04}
bad = {calendar[k] for j in drop for k in (j - 1, j, j + 1) if 0 <= k < len(calendar)}
print(f"{len(data)} stocks; {len(calendar)} days, {len(bad)} left out around expiry")

z = {n: {} for n in HOLDS}
for sym, days_ in data.items():
    bars = px[sym]
    for i, (_, _, sd) in days_.items():
        if i + 1 >= len(bars) or bars[i + 1][1] <= 0:
            continue
        for n in HOLDS:
            if i + n < len(bars):
                m = bars[i + n][2] / bars[i + 1][1] - 1
                if abs(m) < 0.4:
                    z[n].setdefault(bars[i][0], {})[sym] = m / (sd * math.sqrt(n))

share = {}


def any_stock(n, day, sign, k):
    if (n, day, sign, k) not in share:
        v = z[n][day].values()
        share[(n, day, sign, k)] = sum(x * sign > -k for x in v) / len(v)
    return share[(n, day, sign, k)]


rows = []  # (day, sym, sign, "B"uild or "U"nwind yesterday, today)
for sym, days_ in data.items():
    for i, (pc, oc, _) in days_.items():
        prev = days_.get(i - 1)
        day = px[sym][i][0]
        if not prev or day in bad or px[sym][i - 1][0] in bad or pc * prev[0] <= 0 or oc == 0 or prev[1] == 0:
            continue
        rows.append((day, sym, 1 if pc > 0 else -1, "B" if prev[1] > 0 else "U", "B" if oc > 0 else "U"))
days = sorted({r[0] for r in rows})
mid = days[len(days) // 2]
for sign, label, names in ((-1, "BEARISH (bear call spread)", {"B": "short build-up", "U": "long unwinding"}),
                           (1, "BULLISH (bull put spread)", {"B": "long build-up", "U": "short covering"})):
    print(f"\n{label}: edge in points over any stock the same day")
    for pair in ("BU", "UB", "BB", "UU"):
        print(f"  {names[pair[0]]} then {names[pair[1]]}")
        for n in HOLDS:
            sel = [r for r in rows if r[2] == sign and r[3] + r[4] == pair and r[1] in z[n].get(r[0], {})]
            cells = []
            for k in (0.0, 1.0):
                diff = [(r[0], (z[n][r[0]][r[1]] * sign > -k) - any_stock(n, r[0], sign, k)) for r in sel]
                per = {}
                for d_, e in diff:
                    per.setdefault(d_, []).append(e)
                daily = [S.fmean(v) for v in per.values()]
                t = S.fmean(daily) / (S.stdev(daily) / math.sqrt(len(daily) / n))
                hit = S.fmean([(z[n][r[0]][r[1]] * sign > -k) for r in sel])
                halves = [S.fmean([e for d_, e in diff if (d_ < mid) == first]) for first in (True, False)]
                cells.append(f"{'right way' if not k else 'not 1 dev against'}={hit:5.1%} edge={S.fmean([e for _, e in diff]) * 100:+5.1f} "
                             f"({halves[0] * 100:+.1f}/{halves[1] * 100:+.1f}) t={t:+.1f}")
            print(f"    {n:2}d n={len(sel):5}  " + " | ".join(cells))
