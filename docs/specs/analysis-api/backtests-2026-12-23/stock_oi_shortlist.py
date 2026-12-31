"""Stocks where two days of short build-up beat the stock's own ordinary days in BOTH halves, and how many pass the same rule with
random entry dates (the luck line). Run after stock_oi_bystock.py."""
import random

ns = {}
exec(open("/tmp/sbt/stock_oi_bystock.py").read().split('\nprint(f"{len(res)}')[0], ns)
res, stats, mid = ns["res"], ns["stats"], ns["mid"]
first, second = (lambda d: d < mid), (lambda d: d >= mid)


def passes(sym):
    a, b = stats(sym, first), stats(sym, second)
    if not a or not b or a["n"] < 8 or b["n"] < 8:
        return None
    if all(s["right"] > s["own_right"] and s["safe"] > s["own_safe"] and s["edge"] > 0 for s in (a, b)):
        return min(a["right"] - a["own_right"], b["right"] - b["own_right"]) + min(a["safe"] - a["own_safe"], b["safe"] - b["own_safe"])
    return None


eligible = [s for s in res if (stats(s, first) or {}).get("n", 0) >= 8 and (stats(s, second) or {}).get("n", 0) >= 8]
found = sorted(((passes(s), s) for s in eligible if passes(s) is not None), reverse=True)
print(f"{len(eligible)} stocks with 8+ trades in each half; {len(found)} pass")

real = {s: res[s][0] for s in eligible}
random.seed(1)
counts = []
for _ in range(200):
    for s in eligible:
        own = res[s][1]
        res[s] = (random.sample(own, len(real[s])), own)
    counts.append(sum(passes(s) is not None for s in eligible))
for s in eligible:
    res[s] = (real[s], res[s][1])
counts.sort()
print(f"with random entry dates: typically {counts[100]} pass (9 times in 10 between {counts[10]} and {counts[190]})")

print("\nTOP 10, whole period")
for _, sym in found[:10]:
    s = stats(sym, lambda d: True)
    a, b = stats(sym, first), stats(sym, second)
    print(f"  {sym:12} n={s['n']:3} fell={s['right']:4.0%} (any {s['own_right']:4.0%})  not 3% up={s['safe']:4.0%} (any {s['own_safe']:4.0%})"
          f"  avg fall={s['avg']:+.2%} | halves fell {a['right']:.0%}/{b['right']:.0%}, not 3% up {a['safe']:.0%}/{b['safe']:.0%}")
