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
    row = {"bars": bars, "at": at, "d": d, "exp": expiry(d), "vix": prior[-1], "spot": spot, "sigma": sigma,
           "up": (max(c.high for c in after) - spot) / sigma, "dn": (spot - min(c.low for c in after)) / sigma,
           "end": (after[-1].close - spot) / sigma, "gap": abs(bars[0][1].open - prev_close) / sigma,
           "or": (max(c.high for c in first) - min(c.low for c in first)) / sigma, "zones": {}}
    rows.append(row)

import os, time as clock, requests
from app.providers import dhan
dhan.load_persisted_credentials()
CACHE = "/tmp/sbt/lazy"; os.makedirs(CACHE, exist_ok=True)
LOT, COST, WING = 65, 130.0, 100  # charges per one-lot spread, in and out
spans = {}
i = 0
while i < len(days):
    pair = i + 1 < len(days) and (days[i + 1] - days[i]).days == 1
    for d in days[i:i + (2 if pair else 1)]:
        spans[d] = (days[i], days[i + 1] if pair else days[i])
    i += 2 if pair else 1
mem, calls, bad = {}, 0, 0

def series(day, side, off):
    """epoch -> (close, strike) for the rolling strike `off` steps from the money, current weekly expiry."""
    global calls, bad
    a, z = spans[day]
    name = f"{a}_{side}_{off}"
    if name in mem:
        return mem[name]
    path = f"{CACHE}/{name}.json"
    if os.path.exists(path):
        leg = json.load(open(path))
    else:
        leg = None
        for attempt in range(5):
            H = {"Accept": "application/json", "Content-Type": "application/json", "access-token": dhan.current_access_token(), "client-id": dhan.settings.dhan_client_id}
            try:
                r = requests.post(dhan.ROLLING_OPTION_URL, headers=H, timeout=60, json={"securityId": 13, "exchangeSegment": "NSE_FNO", "instrument": "OPTIDX",
                    "expiryFlag": "WEEK", "expiryCode": 1, "strike": "ATM" if off == 0 else f"ATM{off:+d}", "drvOptionType": "CALL" if side == "ce" else "PUT",
                    "requiredData": ["close", "strike", "spot"], "fromDate": a.isoformat(), "toDate": z.isoformat(), "interval": "5"})
            except Exception as exc:
                print("retry", exc, flush=True); clock.sleep(20); continue
            calls += 1; clock.sleep(0.5)
            if r.status_code == 200:
                leg = (r.json().get("data") or {}).get(side) or {}
                json.dump(leg, open(path, "w")); break
            print("status", r.status_code, r.text[:120], name, flush=True)
            if r.status_code == 401:
                raise SystemExit("token rejected")
            if r.status_code == 400:
                bad += 1
                if bad > 40:
                    raise SystemExit("too many rejected requests")
                leg = {}; break
            clock.sleep(60)
        leg = leg or {}
        if calls and calls % 250 == 0:
            print("requests so far", calls, flush=True)
    mem[name] = {t: (c, float(k)) for t, c, k in zip(leg.get("timestamp") or [], leg.get("close") or [], leg.get("strike") or [])}
    return mem[name]

def price(row, side, strike, when, short=None):
    """The option's close at `when` (the 5min bar ending then); None if it is more than 10 strikes from the money."""
    ts = int((when - timedelta(minutes=5)).timestamp())
    spot = next(c.close for a, c in reversed(row["bars"]) if a < when)
    off = round((strike - round(spot / 50) * 50) / 50)
    for _ in range(3):
        if abs(off) > 10:
            if short is None:
                return None  # at entry there is nothing to stand in for it
            if (off > 0) == (side == "ce"):  # far out of the money: carry on the decay between the last two strikes seen
                sgn = 1 if side == "ce" else -1
                p9, p10 = series(row["d"], side, 9 * sgn).get(ts), series(row["d"], side, 10 * sgn).get(ts)
                if not p10 or not p9:
                    return None
                return p10[0] * min(1.0, p10[0] / p9[0] if p9[0] else 0.0) ** (abs(off) - 10)
            seen = next(c.close for a, c in reversed(row["bars"]) if a < when)
            return max(0.0, (seen - strike) if side == "ce" else (strike - seen))  # deep in the money: intrinsic value
        got = series(row["d"], side, off).get(ts)
        if got is None:
            return None
        if got[1] == strike:
            return got[0]
        off += int(round((strike - got[1]) / 50))
    return None

def trade(row, k, stop):
    entry = row["bars"][row["at"]][0]
    end = entry.replace(hour=15, minute=15)
    out = {}
    for side, sign in (("ce", 1), ("pe", -1)):
        level = row["spot"] + sign * k * row["sigma"]
        short = (math.ceil(level / 50) if sign == 1 else math.floor(level / 50)) * 50
        long = short + sign * WING
        s0, l0 = price(row, side, short, entry), price(row, side, long, entry)
        when, touched = end, False
        for a, c in row["bars"][row["at"]:]:
            if a >= end:
                break
            if (c.high >= short) if sign == 1 else (c.low <= short):
                touched = True
                if stop:
                    when = a + timedelta(minutes=5 - a.minute % 5)
                break
        s1, l1 = price(row, side, short, when, True), price(row, side, long, when, False)
        if None in (s0, l0, s1, l1):
            return None
        out[side] = {"credit": s0 - l0, "points": (s0 - l0) - min(max(s1 - l1, 0.0), WING), "naked": s0 - s1, "touched": touched}
    return out

def show(label, got, slip, naked=False):
    pnl = [((t["ce"]["naked"] + t["pe"]["naked"] - 4 * slip) * LOT - COST) if naked else
           ((t["ce"]["points"] + t["pe"]["points"] - 8 * slip) * LOT - 2 * COST) for _, t in got]
    if not pnl:
        print(f"  {label:34} no days"); return
    run = peak = dd = 0
    for x in pnl:
        run += x; peak = max(peak, run); dd = min(dd, run - peak)
    print(f"  {label:34} days {len(pnl):3} win {100*sum(x>0 for x in pnl)/len(pnl):3.0f}% total {sum(pnl):+8.0f} per_day {sum(pnl)/len(pnl):+5.0f} "
          f"worst_day {min(pnl):+7.0f} worst_fall {dd:+8.0f} without_best10 {sum(sorted(pnl)[:-10]):+8.0f}")

for k in (1.0, 1.5):
    for stop in (False, True):
        got, missing, skipped = [], 0, []
        for row in sorted(rows, key=lambda r: r["d"]):
            t = trade(row, k, stop)
            if t is None:
                missing += 1
                skipped.append(row)
            else:
                got.append((row, t))
        cred = [t["ce"]["credit"] + t["pe"]["credit"] for _, t in got]
        print(f"\n=== short strikes {k} deviation, {'exit a side when NIFTY reaches its short strike' if stop else 'hold to 15:15'} | priced {len(got)} days, missing {missing}")
        if not got:
            continue
        for lab, rs in (("priced", [r for r, _ in got]), ("not priced", skipped)):
            if rs:
                print(f"  {lab} days: average VIX {sum(r['vix'] for r in rs)/len(rs):.1f}, 1 sigma reached {100*sum(max(r['up'], r['dn'])>=1 for r in rs)/len(rs):.0f}%")
        print(f"  condor credit: average {sum(cred)/len(cred):.1f} points (Rs{sum(cred)/len(cred)*LOT:.0f}), median {sorted(cred)[len(cred)//2]:.1f}; "
              f"average max loss Rs{sum(WING - c for c in cred)/len(cred)*LOT:.0f}")
        half = got[len(got) // 2][0]["d"]
        half = got[len(got) // 2][0]["d"]
        print("  gross condor points before charges: Rs%+.0f; naked: Rs%+.0f" % (sum(t["ce"]["points"]+t["pe"]["points"] for _,t in got)*LOT, sum(t["ce"]["naked"]+t["pe"]["naked"] for _,t in got)*LOT))
        for slip in (0.0, 0.5):
            print(f" slippage {slip} point per leg per side")
            show("condor, all days", got, slip)
            show("condor, expiry days", [g for g in got if g[0]["exp"]], slip)
            show("condor, other days", [g for g in got if not g[0]["exp"]], slip)
            show("condor, skip wide openings", [g for g in got if g[0]["or"] < 0.59], slip)
            show("naked strangle, all days", got, slip, naked=True)
    print("requests", calls, flush=True)
err = []
for name, got in list(mem.items()):
    day, side, off = name.split("_")
    sgn = 1 if side == "ce" else -1
    if int(off) != 10 * sgn:
        continue
    a, b = mem.get(f"{day}_{side}_{8*sgn}"), mem.get(f"{day}_{side}_{9*sgn}")
    if a and b:
        for t, (c, _) in got.items():
            if t in a and t in b and a[t][0]:
                err.append(b[t][0] * min(1.0, b[t][0] / a[t][0]) - c)
if err:
    err.sort()
    print(f"decay estimate one strike out, against {len(err)} real prices: median error {err[len(err)//2]:+.2f} pts, 90% within {err[len(err)//20]:+.2f} to {err[-len(err)//20]:+.2f}")
print("ALL DONE")
