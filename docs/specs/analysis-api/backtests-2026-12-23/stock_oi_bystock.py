"""Short build-up two days running, stock by stock, held 10 days, one trade at a time. "own" is the same stock's rate on ANY day.
Stocks are picked on the first half only and then read on the second. Run after stock_oi_pairs.py (reuses its loading)."""
import statistics as S

ns = {}
exec(open("/tmp/sbt/stock_oi_pairs.py").read().split("\ndef any_stock(")[0], ns)
data, px, bad = ns["data"], ns["px"], ns["bad"]
N = 10
res = {}
for sym, days_ in data.items():
    bars, trades, own, free = px[sym], [], [], 0
    for i in sorted(days_):
        if i + N >= len(bars) or bars[i + 1][1] <= 0:
            continue
        m = bars[i + N][2] / bars[i + 1][1] - 1  # short: negative is good
        if abs(m) >= 0.4:
            continue
        own.append((bars[i][0], -m))
        prev, today = days_.get(i - 1), days_[i]
        if i < free or not prev or bars[i][0] in bad or bars[i - 1][0] in bad:
            continue
        if prev[0] < 0 and prev[1] > 0 and today[0] < 0 and today[1] > 0:
            trades.append((bars[i][0], -m))
            free = i + N
    res[sym] = (trades, own)
days = sorted({d for t, _ in res.values() for d, _ in t})
mid = days[len(days) // 2]


def stats(sym, keep):
    t = [m for d, m in res[sym][0] if keep(d)]
    o = [m for d, m in res[sym][1] if keep(d)]
    if not t or not o:
        return None
    hit = lambda v, f: sum(f(x) for x in v) / len(v)
    return dict(n=len(t), right=hit(t, lambda x: x > 0), own_right=hit(o, lambda x: x > 0), safe=hit(t, lambda x: x > -0.03),
                own_safe=hit(o, lambda x: x > -0.03), avg=S.fmean(t), edge=S.fmean(t) - S.fmean(o))


def row(sym, keep):
    s = stats(sym, keep)
    if not s:
        return f"  {sym:12} no trades"
    return (f"  {sym:12} n={s['n']:3} fell={s['right']:4.0%} (any day {s['own_right']:4.0%})  "
            f"not 3% up={s['safe']:4.0%} (any {s['own_safe']:4.0%})  avg fall={s['avg']:+.2%}")


print(f"{len(res)} stocks; halves split at {mid}; {N}-day hold")
print("\nLARGE LIQUID NAMES, whole period")
for sym in ("RELIANCE", "HDFCBANK", "ICICIBANK", "SBIN", "INFY", "TCS", "ITC", "AXISBANK", "KOTAKBANK", "LT", "BHARTIARTL",
            "TATASTEEL", "MARUTI", "BAJFINANCE", "HINDUNILVR", "SUNPHARMA"):
    print(row(sym, lambda d: True))
first = lambda d: d < mid
second = lambda d: d >= mid
eligible = [s for s in res if (stats(s, first) or {}).get("n", 0) >= 6 and (stats(s, second) or {}).get("n", 0) >= 4]
best = sorted(eligible, key=lambda s: -stats(s, first)["edge"])[:15]
print(f"\n15 BEST in the first half (of {len(eligible)} with enough trades): first half, then the same stock in the second")
for sym in best:
    print(row(sym, first), "|", row(sym, second).strip()[13:])
for name, group in (("those 15", best), ("all eligible", eligible)):
    for half, keep in (("first", first), ("second", second)):
        a = [stats(s, keep) for s in group]
        print(f"{name:13} {half:6} half: average edge over the stock's own days {S.fmean([x['edge'] for x in a]):+.2%}, "
              f"fell {S.fmean([x['right'] for x in a]):.0%} against {S.fmean([x['own_right'] for x in a]):.0%}")
