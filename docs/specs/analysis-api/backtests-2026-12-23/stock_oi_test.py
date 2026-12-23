"""Does a daily futures OI build-up predict the stock's move over the next 5, 10 and 15 trading days?

Signal at a day's close (total OI of the three monthly futures, price = cash close):
  long build-up: price up and OI up, the OI change at least 1 standard deviation above the stock's own last 20 changes
  short build-up: price down, same OI test
  "2 days": the same direction of price and OI on the previous day too.
Entry at the next day's open, exit at the close N days later. "excess" is the move less the average F&O stock's over the same days,
signed in the trade's direction. t uses one value per signal day and counts only every Nth day as independent.
Input: /tmp/sbt/futoi.json and /tmp/sbt/bars.csv (symbol,bar_date,open,close from market_data.equity_daily_bar)."""
import json, math, statistics as S

oi = json.load(open("/tmp/sbt/futoi.json"))
total = {}
for contract, days in oi.items():
    sym = contract.rsplit("-", 2)[0]
    for day, (_, o) in days.items():
        rec = total.setdefault(sym, {}).setdefault(day, [0, 0])
        rec[0] += o or 0
        rec[1] += 1
px = {}
for line in open("/tmp/sbt/bars.csv").read().split("\n"):
    if line:
        s, day, o, c = line.split(",")
        px.setdefault(s, []).append((day, float(o), float(c)))
for s in px:
    px[s].sort()
HOLDS, BREACH = (5, 10, 15), 0.03
market = {n: {} for n in HOLDS}
rows = []
for sym in sorted(total):
    bars = px.get(sym)
    if not bars or len(bars) < 60:
        continue
    series = total[sym]
    change, prior = [None] * len(bars), [None] * len(bars)
    for i in range(1, len(bars)):
        a, b = series.get(bars[i - 1][0]), series.get(bars[i][0])
        if a and b and a[0] > 0 and a[1] == b[1]:
            change[i] = b[0] / a[0] - 1
        prior[i] = bars[i][2] / bars[i - 1][2] - 1
    for i in range(22, len(bars) - 1):
        day, entry = bars[i][0], bars[i + 1][1]
        moves = {}
        for n in HOLDS:
            if i + n < len(bars) and entry > 0:
                m = bars[i + n][2] / entry - 1
                if abs(m) < 0.4:  # a larger jump is almost always an unadjusted split or bonus
                    moves[n] = m
                    market[n].setdefault(day, []).append(m)
        hist = [x for x in change[i - 20: i] if x is not None]
        if change[i] is None or len(hist) < 15 or change[i] <= 0 or prior[i] == 0:
            continue
        sd = S.pstdev(hist)
        z = (change[i] - S.fmean(hist)) / sd if sd else 0
        sign = 1 if prior[i] > 0 else -1
        two = change[i - 1] is not None and change[i - 1] > 0 and prior[i - 1] * sign > 0
        rows.append((day, sym, sign, z, two, moves))
avg = {n: {d: S.fmean(v) for d, v in market[n].items()} for n in HOLDS}
days = sorted({r[0] for r in rows})
mid = days[len(days) // 2]
print(f"{len({r[1] for r in rows})} stocks, signal days {days[0]} to {days[-1]}; halves split at {mid}")


def base(n, sign):
    """Share of all stock-days that never needed luck: moved our way, and did not go 3% against by the exit."""
    all_moves = [m * sign for v in market[n].values() for m in v]
    return sum(m > 0 for m in all_moves) / len(all_moves), sum(m > -BREACH for m in all_moves) / len(all_moves)


def report(name, keep, sign):
    print(f"\n{name}")
    for n in HOLDS:
        sel = [(r[0], r[5][n] * sign, (r[5][n] - avg[n][r[0]]) * sign) for r in rows if r[2] == sign and n in r[5] and keep(r)]
        if not sel:
            continue
        by_day = {}
        for d_, _, e in sel:
            by_day.setdefault(d_, []).append(e)
        daily = [S.fmean(v) for v in by_day.values()]
        t = S.fmean(daily) / (S.stdev(daily) / math.sqrt(len(daily) / n))
        halves = [S.fmean([e for d_, _, e in sel if (d_ < mid) == first] or [0]) for first in (True, False)]
        b_up, b_hold = base(n, sign)
        print(f"  {n:2}d n={len(sel):5} right={sum(m > 0 for _, m, _ in sel) / len(sel):5.1%} (any stock {b_up:5.1%})  "
              f"not 3% against={sum(m > -BREACH for _, m, _ in sel) / len(sel):5.1%} (any {b_hold:5.1%})  "
              f"excess={S.fmean([e for *_, e in sel]):+6.2%} halves={halves[0]:+.2%}/{halves[1]:+.2%} t={t:+.1f}")


for sign, label in ((1, "LONG build-up (bull put spread)"), (-1, "SHORT build-up (bear call spread)")):
    report(f"{label}, unusual OI", lambda r: r[3] >= 1, sign)
    report(f"{label}, unusual OI, 2 days", lambda r: r[3] >= 1 and r[4], sign)
