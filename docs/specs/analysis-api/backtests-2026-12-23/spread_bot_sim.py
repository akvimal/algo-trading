# NOT RUN: its option download was stopped part way, so it has produced no results.
"""Spread-bot backtest on NIFTY. Reads /tmp/sbt only. Uses market-data's own regime/structure code and the bot's own pure functions."""
import ast, csv, gzip, json, sys, glob, math
from bisect import bisect_left
from collections import defaultdict, Counter
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo
sys.path[:0] = ["/app"]
from app.domain.candle_aggregation import aggregate_candles
from app.domain.models import Candle
from app.domain.regime import assess_regime
from app.domain.order_blocks import structure_state

IST = ZoneInfo("Asia/Kolkata")
D = "/tmp/sbt/data"
LOT, START, SQUARE_OFF = 65, date(2025, 12, 23), time(15, 15)
FROM, TO, MAX_TRADES, DAY_LOSS, WIDTH = time(9, 45), time(13, 30), 2, 0.02 * 194228, 2
COST = 130.0  # charges for a one-lot spread, both legs, in and out

# the bot's own rules, taken from its source
NEED = {"_lean", "read_votes", "decide_bias", "pick_spread", "combined_levels"}
tree = ast.parse(open("/tmp/sbt/spread_bot.py").read())
body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in NEED) or
        (isinstance(n, ast.Assign) and all(isinstance(t, ast.Name) and t.id.isupper() and t.id != "_IST" for t in n.targets))]
bot = {"Optional": Optional}
exec(compile(ast.Module(body=body, type_ignores=[]), "bot", "exec"), bot)
# past data reaches 10 strikes from the money, so the wall is looked for within 8 to leave room for the far leg
bot["WALL_SEARCH_STRIKES"] = 10 - WIDTH

def load(name):
    with gzip.open(name, "rt") as f:
        return json.load(f)

one = {}
for n in sorted(glob.glob(D + "/spot_*")):
    for x in load(n):
        one[x["timestamp"]] = Candle(**x)
mins = []
for k in sorted(one):
    at = datetime.fromisoformat(k)
    if at.weekday() < 5 and time(9, 15) <= at.time() < time(15, 30):
        mins.append((at, one[k]))
by_day = defaultdict(list)
for at, c in mins:
    by_day[at.date()].append((at, c))
days = sorted(d for d, v in by_day.items() if len(v) >= 300)
bars15 = aggregate_candles([c for _, c in mins], "15min", 15)
at15 = [datetime.fromisoformat(c.timestamp) for c in bars15]

chain = {1: defaultdict(dict), 2: defaultdict(dict)}  # code -> epoch -> strike -> {side: (close, oi)}
for n in glob.glob(D + "/o*"):
    code, _off, side, _a = n.rsplit("/", 1)[1][1:].split("_")
    x, key = load(n), "ce" if side == "CALL" else "pe"
    for t, c, oi, k in zip(x.get("timestamp") or [], x.get("close") or [], x.get("oi") or [], x.get("strike") or []):
        chain[int(code)][t].setdefault(float(k), {})[key] = (c, oi)

def expiry_day(day):
    tuesday = day + timedelta(days=(1 - day.weekday()) % 7)
    if tuesday > days[-1]:
        return day == tuesday
    d = tuesday
    while d not in by_day or len(by_day[d]) < 300:
        d -= timedelta(days=1)
    return d == day

def reads(t):
    """(trend vote word, structure word) as the bot would have read them at t, forming candle included."""
    day_bars = by_day[t.date()]
    bucket = t.replace(minute=t.minute - t.minute % 15, second=0, microsecond=0)
    i = bisect_left(at15, bucket)
    part = [c for at, c in day_bars if bucket <= at < t]
    partial = [Candle(**{**part[0].model_dump(), "high": max(c.high for c in part), "low": min(c.low for c in part), "close": part[-1].close})] if part else []
    def window(n):
        return bars15[bisect_left(at15, datetime.combine(t.date() - timedelta(days=n), time(0), tzinfo=at15[0].tzinfo)):i] + partial
    return assess_regime(window(14)).regime, structure_state(window(7), swing_lookback=5)[0]

def oi_read(code, t):
    now = chain[code].get(int((t - timedelta(minutes=5)).timestamp()))
    if not now:
        return None
    def score(back):
        then = chain[code].get(int((t - timedelta(minutes=5 + back)).timestamp()))
        if not then:
            return None
        total = chg_c = chg_p = 0
        for k, v in now.items():
            w = then.get(k)
            if w and len(v) == 2 and len(w) == 2:
                total += v["ce"][1] + v["pe"][1]
                chg_c += v["ce"][1] - w["ce"][1]
                chg_p += v["pe"][1] - w["pe"][1]
        return (chg_p - chg_c) / total * 100 if total else None
    s = score(15)
    s = score(5) if s is None else s
    if s is None:
        return None
    return "neutral" if abs(s) < 0.5 else "bullish" if s > 0 else "bearish"

SPOT_AT = {at: c for at, c in mins}
have = {c: {datetime.fromtimestamp(t, IST).date() for t in chain[c]} for c in chain}
chosen = [d for d in days if d >= START and d in have[2 if expiry_day(d) else 1]]
cache = {}  # t -> votes
for day in chosen:
    t = datetime.combine(day, FROM, tzinfo=mins[0][0].tzinfo)
    while t.time() < TO:
        regime, structure = reads(t)
        oi = oi_read(2 if expiry_day(day) else 1, t)
        cache[t] = bot["read_votes"]({"regime": regime}, {"direction": oi}, {"trend": structure}, None)
        t += timedelta(minutes=5)

def run(min_votes, slip):
    """slip: points lost per leg per side."""
    trades, why = [], Counter()
    for day in chosen:
        code = 2 if expiry_day(day) else 1
        t = datetime.combine(day, time(9, 45), tzinfo=mins[0][0].tzinfo)
        held, entries, day_pnl, seen = None, 0, 0.0, {}
        while t.time() <= SQUARE_OFF:
            book = chain[code].get(int((t - timedelta(minutes=5)).timestamp())) or {}
            if held:
                side, ks, kl = held["side"], held["short_strike"], held["long_strike"]
                for k in (ks, kl):
                    if side in book.get(k, {}):
                        seen[k] = book[k][side][0]
                net = seen[kl] - seen[ks]
                window = [c for at, c in by_day[day] if t - timedelta(minutes=5) <= at < t]
                hit = any(c.low <= ks for c in window) if side == "pe" else any(c.high >= ks for c in window)
                reason = "wall broken" if hit else "stop" if net <= held["stop"] else "target" if net >= held["target"] else "square-off" if t.time() >= SQUARE_OFF else None
                if reason:
                    pnl = (net - held["net"] - 4 * slip) * LOT - COST
                    trades.append({**held["row"], "exit": f"{t:%H:%M}", "reason": reason, "pnl": pnl, "points": net - held["net"]})
                    day_pnl += pnl
                    held = None
            if held is None and t.time() < TO and entries < MAX_TRADES and day_pnl > -DAY_LOSS:
                bias, _ = bot["decide_bias"](cache[t], min_votes)
                if bias and book:
                    spot_bar = SPOT_AT.get(t - timedelta(minutes=1))
                    if spot_bar:
                        ch = {"underlying_last_price": spot_bar.close, "strikes": [{"strike": k, **{s: {"last_price": v[s][0], "oi": v[s][1]} for s in v}} for k, v in sorted(book.items())]}
                        sp = bot["pick_spread"](ch, bias, WIDTH)
                        if isinstance(sp, str):
                            why[sp.split(" (")[0][:45]] += 1
                        else:
                            stop, target = bot["combined_levels"]({**sp, "style": "credit_spread"}) if "STRATEGY_CREDIT" in bot else (0, 0)
                            seen = {sp["short_strike"]: sp["short_ltp"], sp["long_strike"]: sp["long_ltp"]}
                            held = {"side": sp["side"], "short_strike": sp["short_strike"], "long_strike": sp["long_strike"], "stop": stop, "target": target,
                                    "net": sp["long_ltp"] - sp["short_ltp"],
                                    "row": {"day": day, "entry": f"{t:%H:%M}", "bias": bias, "short": sp["short_strike"], "long": sp["long_strike"],
                                            "credit": sp["credit"], "width": sp["width"], "max_loss": sp["max_loss_per_unit"] * LOT}}
                            entries += 1
            t += timedelta(minutes=5)
    return trades, why

def report(label, rows):
    p = [r["pnl"] for r in rows]
    if not p:
        print(f"  {label:14} no trades"); return
    run_ = peak = dd = 0
    for x in p:
        run_ += x; peak = max(peak, run_); dd = min(dd, run_ - peak)
    print(f"  {label:14} trades {len(p):4} win% {100*sum(x>0 for x in p)/len(p):4.0f} net_rs {sum(p):+9.0f} per_trade {sum(p)/len(p):+6.0f} "
          f"gross_rs {sum(r['points'] for r in rows)*LOT:+9.0f} worst_fall {dd:+8.0f} without_best5 {sum(sorted(p)[:-5]):+9.0f}")

print("days", len(chosen), chosen[0], chosen[-1], "| option days with data:", len({datetime.fromtimestamp(t, IST).date() for t in chain[1]}))
for mv in (3, 2):
    for slip in (0.0, 0.5):
        trades, why = run(mv, slip)
        print(f"\n== reads that must agree {mv} (of 3 rebuilt), slippage {slip} pt per leg per side")
        report("all", trades)
        mid = chosen[len(chosen) // 2]
        report("first half", [r for r in trades if r["day"] < mid])
        report("second half", [r for r in trades if r["day"] >= mid])
        if slip == 0.5:
            print("  exits", dict(Counter(r["reason"] for r in trades)))
            for b in ("BUY", "SELL"):
                report("put spreads" if b == "BUY" else "call spreads", [r for r in trades if r["bias"] == b])
            m = defaultdict(float)
            for r in trades:
                m[str(r["day"])[:7]] += r["pnl"]
            print("  months", {k: round(v) for k, v in sorted(m.items())})
            if trades:
                print("  avg credit %.1f of width, avg max loss per lot %.0f, trades whose 1-lot max loss fits 1%% (1942): %d" % (
                    sum(r["credit"] for r in trades) / len(trades), sum(r["max_loss"] for r in trades) / len(trades), sum(r["max_loss"] <= 1942 for r in trades)))
            print("  no spread because", dict(why.most_common(4)))
            with open(f"/tmp/sbt/trades_{mv}.csv", "w", newline="") as f:
                if trades:
                    w = csv.DictWriter(f, trades[0].keys()); w.writeheader(); w.writerows(trades)

# how close are the rebuilt reads to the recorded ones
def at5(stamp):
    a = datetime.fromisoformat(stamp).astimezone(IST)
    return a.replace(minute=a.minute - a.minute % 5, second=0, microsecond=0)
for name, key, col in (("rec_oi.csv", "oi", "direction"), ("rec_votes.csv", None, None)):
    agree, total = Counter(), Counter()
    for r in csv.DictReader(open("/tmp/sbt/" + name)):
        t = at5(r["at"])
        votes = next((v for k, v in cache.items() if k == t), None) if t.date() in by_day else None
        if votes is None:
            continue
        pairs = [("oi", {"bullish": 1, "bearish": -1}.get(r[col], 0))] if key else [(k, int(r[k])) for k in ("trend", "structure") if r.get(k)]
        for k, real in pairs:
            total[k] += 1
            agree[k] += votes[k] == real
            total[k + " opposite"] += 1
            agree[k + " opposite"] += votes[k] * real == -1
    print("\nrebuilt vs recorded:", {k: f"{100*agree[k]/total[k]:.0f}% of {total[k]}" for k in total})
