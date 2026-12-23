"""EMA 14/20 trailing signals (the earlier backtest's trades) priced on past weekly option premiums: a bought ATM option vs a debit spread.
Reads /tmp/sbt; writes only /tmp/sbt."""
import csv, gzip, json, glob, os, sys, time as clock, requests
from bisect import bisect_left
from datetime import date, datetime, time, timedelta
sys.path[:0] = ["/tmp/sbt", "/app"]
import nse_rules
from app.domain.candle_aggregation import aggregate_candles
from app.domain.models import Candle
from app.providers import dhan
dhan.load_persisted_credentials()

one = {}
for n in glob.glob("/tmp/sbt/data/spot_*"):
    for x in json.load(gzip.open(n, "rt")):
        one[x["timestamp"]] = Candle(**x)
mins = [(datetime.fromisoformat(k), one[k]) for k in sorted(one)]
mins = [(a, c) for a, c in mins if a.weekday() < 5 and time(9, 15) <= a.time() < time(15, 30)]
tz = mins[0][0].tzinfo
days = sorted({a.date() for a, _ in mins})
three = aggregate_candles([c for _, c in mins], "3min", 3)
bars = [{"at": c.timestamp, "open": c.open, "high": c.high, "low": c.low, "close": c.close} for c in three]
closes_at = [datetime.fromisoformat(b["at"]) + timedelta(minutes=3) for b in bars]

def stop_distance(when, sign):
    i = bisect_left(closes_at, when)
    seen = bars[max(0, i - 40): i + 1]
    entry, buffer = seen[-1]["close"], 0.5 * nse_rules.atr(seen)
    found = [p for _, p in nse_rules.swings(seen, "low" if sign == 1 else "high") if (entry - p) * sign > 0]
    edge = found[-1] if found else (min(b["low"] for b in seen[-5:]) if sign == 1 else max(b["high"] for b in seen[-5:]))
    return abs(entry - (edge - sign * buffer))

CACHE = "/tmp/sbt/lazy1"; os.makedirs(CACHE, exist_ok=True)
spans, i = {}, 0
while i < len(days):
    pair = i + 1 < len(days) and (days[i + 1] - days[i]).days == 1
    for d in days[i:i + (2 if pair else 1)]:
        spans[d] = (days[i], days[i + 1] if pair else days[i])
    i += 2 if pair else 1
mem, calls, bad = {}, 0, 0

def series(day, side, off):
    global calls, bad
    a, z = spans[day]
    name = f"{a}_{side}_{off}"
    if name in mem:
        return mem[name]
    path = f"{CACHE}/{name}.json"
    leg = json.load(open(path)) if os.path.exists(path) else None
    if leg is None:
        for attempt in range(5):
            H = {"Accept": "application/json", "Content-Type": "application/json", "access-token": dhan.current_access_token(), "client-id": dhan.settings.dhan_client_id}
            try:
                r = requests.post(dhan.ROLLING_OPTION_URL, headers=H, timeout=90, json={"securityId": 13, "exchangeSegment": "NSE_FNO", "instrument": "OPTIDX",
                    "expiryFlag": "WEEK", "expiryCode": 1, "strike": "ATM" if off == 0 else f"ATM{off:+d}", "drvOptionType": "CALL" if side == "ce" else "PUT",
                    "requiredData": ["close", "strike"], "fromDate": a.isoformat(), "toDate": z.isoformat(), "interval": "1"})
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
        if calls and calls % 200 == 0:
            print("requests so far", calls, flush=True)
    mem[name] = {t: (c, float(k)) for t, c, k in zip(leg.get("timestamp") or [], leg.get("close") or [], leg.get("strike") or [])}
    return mem[name]

SPOT = {a: c.close for a, c in mins}

def price(day, side, strike, when):
    """Close of the 1min bar ending at `when` (up to 5 minutes earlier if the strike did not trade)."""
    for back in range(1, 6):
        at = when - timedelta(minutes=back)
        spot = SPOT.get(at)
        if spot is None:
            continue
        off = round((strike - round(spot / 50) * 50) / 50)
        for _ in range(3):
            if abs(off) > 10:
                return None
            got = series(day, side, off).get(int(at.timestamp()))
            if got is None:
                break
            if got[1] == strike:
                return got[0]
            off += int(round((strike - got[1]) / 50))
    return None

sig = [r for r in csv.DictReader(open("/tmp/sbt/ema.csv")) if r["exit_rule"] == "trailing"]
out, missing = [], 0
for r in sig:
    d = date.fromisoformat(r["day"])
    t0 = datetime.combine(d, time.fromisoformat(r["entry_time"]), tzinfo=tz)
    t1 = datetime.combine(d, time.fromisoformat(r["exit_time"]), tzinfo=tz)
    sign = 1 if r["direction"] == "long" else -1
    side = "ce" if sign == 1 else "pe"
    k = round(float(r["entry"]) / 50) * 50
    legs = {w: (price(d, side, k + sign * w, t0), price(d, side, k + sign * w, t1)) for w in (0, 100, 200)}
    if None in legs[0]:
        missing += 1
        continue
    b0, b1 = legs[0]
    row = {"day": d, "stop": stop_distance(t0, sign), "index": float(r["points"]), "premium": b0, "naked": b1 - b0}
    for w in (100, 200):
        s0, s1 = legs[w]
        row[w] = None if None in (s0, s1) else (b1 - b0) - (s1 - s0)
        row[f"debit{w}"] = None if s0 is None else b0 - s0
    out.append(row)

LOT = 65
FEE = {"naked": 65.0, 100: 130.0, 200: 130.0}  # charges, one lot, in and out
LEGS = {"naked": 1, 100: 2, 200: 2}
NAME = {"naked": "bought option", 100: "debit spread 100 wide", 200: "debit spread 200 wide"}

def show(label, rows, key, slip):
    rs = [r for r in rows if r[key] is not None]
    p = [(r[key] - 2 * slip * LEGS[key]) * LOT - FEE[key] for r in rs]
    if not p:
        print(f"  {label:22} no trades"); return
    run = peak = dd = 0
    for x in p:
        run += x; peak = max(peak, run); dd = min(dd, run - peak)
    print(f"  {label:22} trades {len(p):3} win {100*sum(x>0 for x in p)/len(p):3.0f}% before_costs {sum(r[key] for r in rs)*LOT:+8.0f} net {sum(p):+8.0f} "
          f"per_trade {sum(p)/len(p):+5.0f} worst {min(p):+6.0f} worst_fall {dd:+7.0f} without_best5 {sum(sorted(p)[:-5]):+8.0f}")

print("signals", len(sig), "priced", len(out), "missing", missing, "| requests", calls)
last60 = set(sorted({r["day"] for r in out})[-60:])
half = out[len(out) // 2]["day"]
moved = [r["naked"] / r["index"] for r in out if abs(r["index"]) > 30]
moved.sort()
print("option points per index point on moves over 30: median %.2f (the earlier estimate assumed 0.50)" % moved[len(moved) // 2])
print("index points total %+.0f | earlier option estimate Rs%+.0f | average premium %.0f | median stop %.0f pts" % (
    sum(r["index"] for r in out), sum(r["index"] for r in out) * LOT * 0.5, sum(r["premium"] for r in out) / len(out), sorted(r["stop"] for r in out)[len(out) // 2]))
fits = [r for r in out if r["stop"] * 0.5 * LOT <= 1940]
for key in ("naked", 100, 200):
    for slip in (0.0, 0.5):
        print(f"\n== {NAME[key]}, slippage {slip} pt per leg per side")
        show("all", out, key, slip)
        show("first half", [r for r in out if r["day"] < half], key, slip)
        show("second half", [r for r in out if r["day"] >= half], key, slip)
        show("last 60 trading days", [r for r in out if r["day"] in last60], key, slip)
        show("only trades within 1%", fits, key, slip)
print("ALL DONE")
