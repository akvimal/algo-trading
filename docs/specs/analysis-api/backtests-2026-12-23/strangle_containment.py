import gzip, json, glob, sys, math, urllib.request
from collections import defaultdict
from datetime import date, datetime, time, timedelta
sys.path[:0] = ["/app"]
from app.domain.candle_aggregation import aggregate_candles
from app.domain.models import Candle
from app.domain.order_blocks import detect_order_blocks

one = {}
for n in glob.glob("/tmp/sbt/data/spot_*"):
    for x in json.load(gzip.open(n, "rt")):
        one[x["timestamp"]] = Candle(**x)
mins = [(datetime.fromisoformat(k), one[k]) for k in sorted(one)]
mins = [(a, c) for a, c in mins if a.weekday() < 5 and time(9, 15) <= a.time() < time(15, 30)]
by_day = defaultdict(list)
for a, c in mins:
    by_day[a.date()].append((a, c))
days = sorted(d for d, v in by_day.items() if len(v) >= 300)
vix = {date.fromisoformat(x["timestamp"][:10]): x["close"] for x in json.load(urllib.request.urlopen(
    "http://localhost:8000/candles/history?exchange=NSE&symbol=INDIA%20VIX&interval=daily&from=2025-12-01&to=2026-12-23", timeout=60))}
frames = {m: aggregate_candles([c for _, c in mins], f"{m}min", m) for m in (15, 60)}
starts = {m: [datetime.fromisoformat(c.timestamp) for c in v] for m, v in frames.items()}

def expiry(day):
    t = day + timedelta(days=(1 - day.weekday()) % 7)
    if t > days[-1]:
        return day == t
    while t not in days:
        t -= timedelta(days=1)
    return t == day

rows = []
for i, d in enumerate(days):
    if d < date(2025, 12, 23) or i == 0:
        continue
    prior = [v for k, v in sorted(vix.items()) if k < d]
    bars = by_day[d]
    at = next((j for j, (a, _) in enumerate(bars) if a.time() >= time(9, 45)), None)
    if not prior or at is None:
        continue
    spot = bars[at - 1][1].close
    after = [c for a, c in bars[at:] if a.time() < time(15, 15)]
    sigma = spot * prior[-1] / 100 / math.sqrt(252)
    prev_close = by_day[days[i - 1]][-1][1].close
    first = [c for _, c in bars[:at]]
    row = {"d": d, "exp": expiry(d), "vix": prior[-1], "spot": spot, "sigma": sigma,
           "up": (max(c.high for c in after) - spot) / sigma, "dn": (spot - min(c.low for c in after)) / sigma,
           "end": (after[-1].close - spot) / sigma, "gap": abs(bars[0][1].open - prev_close) / sigma,
           "or": (max(c.high for c in first) - min(c.low for c in first)) / sigma, "zones": {}}
    now = bars[at][0]
    for m in (15, 60):
        window = [c for c, s in zip(frames[m], starts[m]) if now - timedelta(days=14 if m == 15 else 45) <= s and s + timedelta(minutes=m) <= now]
        zones = detect_order_blocks(window, max_zones=30)
        live = [z for z in zones if not z.mitigated]
        above = [z for z in live if z.kind == "supply" and z.proximal > spot]
        below = [z for z in live if z.kind == "demand" and z.proximal < spot]
        s = min(above, key=lambda z: z.proximal) if above else None
        b = max(below, key=lambda z: z.proximal) if below else None
        row["zones"][m] = {"up": (s.distal - spot) / sigma if s else None, "dn": (spot - b.distal) / sigma if b else None}
    rows.append(row)

def pct(x, n):
    return f"{100 * x / n:.0f}%" if n else "-"

def table(label, rs):
    n = len(rs)
    out = [f"{label:28} n={n:3}"]
    for k in (1.0, 1.5, 2.0):
        out.append(f"{k}s: touched {pct(sum(r['up'] >= k or r['dn'] >= k for r in rs), n):>4} closed-out {pct(sum(abs(r['end']) >= k for r in rs), n):>4}")
    print(" | ".join(out))

print("days", len(rows), rows[0]["d"], rows[-1]["d"], "avg VIX %.1f avg 1 sigma %.0f pts" % (sum(r["vix"] for r in rows) / len(rows), sum(r["sigma"] for r in rows) / len(rows)))
table("all days", rows)
table("expiry days", [r for r in rows if r["exp"]])
table("other days", [r for r in rows if not r["exp"]])
half = len(rows) // 2
table("first half", rows[:half]); table("second half", rows[half:])
for name, key in (("gap at open", "gap"), ("first 30min range", "or"), ("VIX", "vix")):
    srt = sorted(rows, key=lambda r: r[key]); t = len(srt) // 3
    for lab, part in (("low", srt[:t]), ("middle", srt[t:-t]), ("high", srt[-t:])):
        table(f"{name} {lab} ({part[0][key]:.2f}-{part[-1][key]:.2f})", part)

print("\nZONES: far edge of the nearest untested zone, vs a plain level the same distance away")
for m in (15, 60):
    for side, name in (("up", "supply above"), ("dn", "demand below")):
        have = [r for r in rows if r["zones"][m][side] is not None]
        if not have:
            print(m, name, "none"); continue
        dist = sorted(r["zones"][m][side] for r in have)
        actual = sum(r[side] >= r["zones"][m][side] for r in have)
        plain = sum(sum(x[side] >= r["zones"][m][side] for x in rows) / len(rows) for r in have)
        print(f"  {m}min {name}: on {len(have)} days, median {dist[len(dist)//2]:.2f} sigma away | broken {pct(actual, len(have))} | plain level {100*plain/len(have):.0f}%")
        far = [r for r in have if r["zones"][m][side] >= 1.0]
        if far:
            plain = sum(sum(x[side] >= r["zones"][m][side] for x in rows) / len(rows) for r in far)
            print(f"      only zones 1 sigma or more away: {len(far)} days, broken {pct(sum(r[side] >= r['zones'][m][side] for r in far), len(far))} vs plain {100*plain/len(far):.0f}%")
