#!/usr/bin/env python
"""Nifty 500 base-breakout scan with a paper-trade log. Reads the dev database, places no orders, writes only the log CSV.

    python scripts/breakout_scan.py [--capital 500000]     run after the day's candles are stored (or at the weekend)

Scan (latest daily bar): a close above the high of the ~4-month base that ended 10 sessions ago, at most 10% past it, base
no deeper than 30%, 5-day volume at least 1.5x normal, a 3%+ day in the last 7, above the 50-day average, turnover 20 cr+.

Log rules, replayed from daily candles on every run so a row can be recomputed at any time:
  entry   first trade above the 5-day high within 5 sessions; no entry if the open is more than 3% above it
  stop    lower of the breakout level and the 5-day low, then raised to the 5-session low after each close
  exit    the stop (or the open if it gaps below), or the close of the 10th session if not yet up by the initial risk
  result  in R (multiples of the initial risk), after an assumed 0.25% round-trip cost
The `notes` column is yours; everything else is rewritten.
"""

import argparse
import csv
import io
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "journal" / "breakout-trades.csv"
FIELDS = ["symbol", "signal_date", "breadth_pct", "close", "breakout_level", "trigger", "initial_stop", "risk_pct", "qty",
          "status", "entry_date", "entry", "stop", "exit_date", "exit", "r", "notes"]
COST = 0.0025
ENTRY_DAYS, TIME_EXIT_DAYS, MAX_CHASE = 5, 10, 0.03

QUERY = """
copy (
  with latest as (select max(snapshot_date) d from market_data.equity_screener_snapshot)
  select b.symbol, b.bar_date, b.open, b.high, b.low, b.close, b.volume
  from market_data.equity_daily_bar b
  join market_data.equity_screener_snapshot s on s.symbol = b.symbol and s.snapshot_date = (select d from latest)
  where b.exchange = 'NSE' and s.index_memberships::text like '%NIFTY500%' and b.bar_date > current_date - 400
  order by b.symbol, b.bar_date
) to stdout with csv
"""


def load() -> dict:
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "sh", "-c", 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'],
        input=QUERY.replace("\n", " "), capture_output=True, text=True, cwd=ROOT, check=True,
    ).stdout
    bars = defaultdict(list)
    for symbol, day, o, h, l, c, v in csv.reader(io.StringIO(out)):
        bars[symbol].append({"day": day, "o": float(o), "h": float(h), "l": float(l), "c": float(c), "v": float(v or 0)})
    return bars


def mean(values) -> float:
    values = list(values)
    return sum(values) / len(values)


def jumped(b: list) -> bool:
    """A one-day move this large is usually an unadjusted split or bonus: the levels would be wrong."""
    return any(abs(y["c"] / x["c"] - 1) > 0.3 for x, y in zip(b, b[1:]))


def candidate(b: list):
    """The log row for a symbol whose latest bar passes the scan, else None."""
    if len(b) < 110 or jumped(b[-110:]):
        return None
    last, base = b[-1], b[-90:-10]
    level = max(x["h"] for x in base)
    normal = mean(x["v"] for x in b[-60:-10])
    if not normal or not any(x["c"] > level for x in b[-10:]):
        return None
    checks = (
        0 < last["c"] / level - 1 <= 0.10,
        1 - min(x["l"] for x in base) / level <= 0.30,
        mean(x["v"] for x in b[-5:]) / normal >= 1.5,
        max(y["c"] / x["c"] - 1 for x, y in zip(b[-8:], b[-7:])) >= 0.03,
        last["c"] / b[-2]["c"] - 1 > -0.03,
        last["c"] > mean(x["c"] for x in b[-50:]),
        mean(x["c"] * x["v"] for x in b[-20:]) >= 20e7,
    )
    if not all(checks):
        return None
    trigger = max(x["h"] for x in b[-5:])
    stop = min(level, min(x["l"] for x in b[-5:]))
    return {"signal_date": last["day"], "close": round(last["c"], 2), "breakout_level": round(level, 2),
            "trigger": round(trigger, 2), "initial_stop": round(stop, 2), "risk_pct": round((trigger - stop) / trigger * 100, 1)}


def replay(row: dict, b: list) -> dict:
    """status, entry, stop, exit and R of one logged signal, from the candles after its signal date."""
    trigger, stop = float(row["trigger"]), float(row["initial_stop"])
    out = dict(status="waiting", entry_date="", entry="", stop=stop, exit_date="", exit="", r="")
    start = next((i for i, x in enumerate(b) if x["day"] > row["signal_date"]), len(b))
    entry = risk = None
    held = 0
    for i in range(start, len(b)):
        x = b[i]
        if i and jumped(b[i - 1:i + 1]):  # only up to the exit: a later split must not void a finished trade
            return {**out, "status": "check: price jump (split/bonus?)"}
        if entry is None:
            if i - start >= ENTRY_DAYS or x["o"] <= stop:
                return {**out, "status": "not triggered"}
            if x["h"] <= trigger:
                continue
            if x["o"] > trigger * (1 + MAX_CHASE):
                return {**out, "status": "skipped: gapped up"}
            entry = max(x["o"], trigger)
            risk = entry - stop
            out.update(status="open", entry_date=x["day"], entry=round(entry, 2))
        held += 1
        price = None
        if x["l"] <= stop:
            price = stop if held == 1 else min(x["o"], stop)
        elif held == TIME_EXIT_DAYS and x["c"] < entry + risk:
            price = x["c"]
        if price is not None:
            r = (price - entry - COST * entry) / risk
            return {**out, "status": "closed", "stop": round(stop, 2), "exit_date": x["day"], "exit": round(price, 2), "r": round(r, 2)}
        stop = max(stop, min(y["l"] for y in b[max(i - 4, 0):i + 1]))
        out["stop"] = round(stop, 2)
    if entry is None and len(b) - start >= ENTRY_DAYS:
        out["status"] = "not triggered"
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--capital", type=float, default=500000, help="for qty: 1%% of this is risked per trade")
    args = parser.parse_args()

    bars = load()
    if not bars:
        raise SystemExit("no candles returned - is the dev stack up?")
    latest = max(b[-1]["day"] for b in bars.values())
    current = {s: b for s, b in bars.items() if b[-1]["day"] == latest}
    with50 = [b for b in current.values() if len(b) >= 50]
    breadth = round(100 * mean(b[-1]["c"] > mean(x["c"] for x in b[-50:]) for b in with50))

    rows = []
    if LOG.exists():
        with LOG.open(newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    for row in rows:
        if row["symbol"] in bars:
            row.update(replay(row, bars[row["symbol"]]))

    added = []
    for symbol, b in sorted(current.items()):
        found = candidate(b)
        if not found:
            continue
        recent = {x["day"] for x in b[-20:]}
        if any(r["symbol"] == symbol and (r["status"] in ("waiting", "open") or r["signal_date"] in recent) for r in rows):
            continue
        qty = int(args.capital * 0.01 // (found["trigger"] - found["initial_stop"]))
        qty = min(qty, int(args.capital * 0.25 // found["trigger"]))  # never more than a quarter of capital in one stock
        row = {**dict.fromkeys(FIELDS, ""), "symbol": symbol, "breadth_pct": breadth, "qty": qty, **found}
        row.update(replay(row, b))
        added.append(row)
    rows += added

    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    print(f"data to {latest}; {len(current)} of {len(bars)} Nifty 500 stocks current; {breadth}% above their 50-day average")
    if len(current) < 0.9 * len(bars):
        print("WARNING: many stocks have no candle for this date, so the scan is incomplete")
    print(f"new signals: {len(added)}")
    for r in added:
        print(f"  {r['symbol']:12} close {r['close']:>9} buy above {r['trigger']:>9} stop {r['initial_stop']:>9} risk {r['risk_pct']}% qty {r['qty']}")
    for status in ("open", "waiting"):
        names = [r["symbol"] for r in rows if r["status"] == status and r not in added]
        if names:
            print(f"{status}: {', '.join(names)}")
    closed = [float(r["r"]) for r in rows if r["status"] == "closed"]
    if closed:
        print(f"closed {len(closed)}: {sum(x > 0 for x in closed)} wins, net {sum(closed):+.2f}R, average {mean(closed):+.2f}R")
    print(f"log: {LOG}")


if __name__ == "__main__":
    main()
