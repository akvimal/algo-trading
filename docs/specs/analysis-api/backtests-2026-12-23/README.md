# Backtests, 2026-12-23

Nothing here is wired into the app. Option prices are past weekly premiums from Dhan's `charts/rollingoption`.

## What they showed

| Question | Answer | Script / results |
|---|---|---|
| How often does NIFTY stay within 1 / 1.5 / 2 expected moves (prior day's VIX) from 09:45 to 15:15? | 1: touched on 20% of days; 1.5: 4%; 2: 1%. A narrow first 30 minutes: 10% at 1 deviation. | `strangle_containment.py`, `results-strangle-containment.txt` |
| Do supply / demand zones hold better than a plain level the same distance away? | No (nearest untested 15m and 60m zones). | same |
| Does a daily iron condor or short strangle make money? | No. Condor: about break-even before costs, -Rs60,900 after charges (1 deviation, one lot, 244 days). Strangle: about break-even after charges, negative with slippage. | `condor.py`, `results-condor.txt` |
| EMA 14/20 trailing signals: bought option or debit spread? | Bought ATM option +Rs96,300 net over 253 trades (+Rs28,300 without the best 5); debit spreads lose. | `ema_option_premiums.py`, `results-ema-option-premiums.txt` |

Also from the earlier trade files (`../backtests-2026-12-22/ema-14-20-cross-exit-nifty-12m.csv`): closing and flipping on the opposite
cross made fewer points than ignoring it over 12 months (+3,042 against +4,237) and over the last 60 days with trades.

## Limits

- Bar closes, not bids and offers; charges are estimates (Rs65 a bought option, Rs130 a two-leg spread, one lot); today's lot size (65) all year.
- The EMA rule was chosen after comparing variants on this same year, so its figures probably flatter it. Expiry days are excluded.
- `condor.py`: strikes more than 10 steps from the money are estimated (checked against known prices: 90% within 0.5 point); days whose
  entry strikes are out of range are left out (mostly high VIX: 61 of 245 at 1.5 deviations).

## Running them

Inside the `market-data-backend` container, with a valid Dhan token:

1. Copy these scripts to `/tmp/sbt/` and run `fetch_spot.py`.
2. For the EMA run also copy `ema-14-20-cross-exit-nifty-12m.csv` to `/tmp/sbt/ema.csv`, and the watcher's `app/nse_rules.py` to
   `/tmp/sbt/nse_rules.py` with its `from app.rules import STOP_BUFFER_ATR` line replaced by `STOP_BUFFER_ATR = 0.5`.
3. `spread_bot_sim.py` also needs `execution`'s `spread_bot.py` in `/tmp/sbt/` and option bars that were never fully downloaded.

`charts/rollingoption` accepted at most two calendar days per request here; `DhanProvider` still asks for 30
(`OPTION_HISTORY_MAX_DAYS_PER_CALL`), so option history in Rule backtests is probably failing. Not checked.

## CRUDEOILM trend reversal (price only)

`crude_reversal.py`, `results-crude-reversal.txt`. Separate from the NIFTY runs above: points on the future, not option premiums.

Long (short mirrored): 15min EMA 14 below EMA 20, the last twelve 5min candles reached a 15min demand zone, then a 5min EMA cross up
or a close above the last swing high. Stop: that window's low less 0.5 ATR. One trade at a time, flat by 22:50, 4 points a round trip.

| Version | Trades | Win | Net points | Halves |
|---|---|---|---|---|
| Zone, next zone as target, reward at least 2x risk | 30 | 37% | -97 | +44 / -141 |
| Zone, 2R target | 86 | 35% | -616 | -105 / -510 |
| Zone, trailing stop | 92 | 37% | -373 | -257 / -115 |
| No zone, 2R target | 193 | 39% | -641 | -268 / -373 |
| No zone, trailing stop | 222 | 44% | +423 | -480 / +903 |

No reliable edge. The one positive version is -676 without its 5 best trades. The OI filter is **not** tested: only 2 days of
CRUDEOILM OI by strike were stored. Limits: the January contract only (not the near month for most of the period), 95 days, and the
definitions of zone touch, swing and stop were chosen here (not tuned). Ignore the `R/trade` column in the results: a few trades
with a very small risk dominate the average.

To run: inside `market-data-backend`, from its app folder, `python - < crude_reversal.py`. It caches the candles in `/tmp/crude5.json`.

## CRUDEOILM 15min SuperTrend (10, 3)

`crude_supertrend.py` (run after `crude_reversal.py`, which caches the candles), `results-crude-supertrend.txt`. Same data, costs and
limits. Enter on a flip's close, leave on the opposite flip.

| Version | Trades | Win | Net points | Halves | Max drawdown |
|---|---|---|---|---|---|
| Intraday, flat by 22:45 | 187 | 35% | -1,477 | -2,709 / +1,232 | 2,847 |
| Held until the opposite flip | 198 | 30% | -4,107 | -5,104 / +997 | 5,506 |

Loses over the period; only the second half is positive, and that is -311 (intraday) without its 5 best trades.

## CRUDEOILM RSI and CCI breakouts

`crude_momentum.py` (run after `crude_reversal.py`), `results-crude-momentum.txt`. Long when RSI(14) crosses above 70 or CCI(20)
above +100, short below 30 or -100; exit back through the middle or on a 3 ATR trailing stop; flat by 22:45. All eight versions
(two indicators, 5 and 15min, two exits) lost over the 95 days, from -689 points (RSI 15min, trailing) to -9,992 (CCI 5min).

## CRUDEOILM: every entry with the app's own stop and trailing

`crude_app_trail.py`, `results-crude-app-trail.txt`. Uses `ema_rules.first_stop` / `trail` from the watcher, with its limits (one
trade at a time, 4 entries a day, 09:15-22:30, flat at 22:50), applied on each entry's own candle size. No target.

The rule running on the watcher (EMA 14/20, 5min) lost: 223 trades, 32% winners, -1,595 points (-1,022 then -573). Every other
entry lost too except the reversal without a zone (+267: -784 then +1,051, -963 without its 5 best trades).

To run: copy the four `crude_*.py` scripts to `/tmp/sbt/` in `market-data-backend`, with the watcher's `ema_rules.py` and
`nse_rules.py` (replace `from app import nse_rules` with `import nse_rules`, and the `from app.rules import STOP_BUFFER_ATR` line
with `STOP_BUFFER_ATR = 0.5`), run `crude_reversal.py` once, then `python /tmp/sbt/crude_app_trail.py`.

## CRUDEOILM: 3min entries at a 3min zone inside a 15min zone

`crude_zones_3m.py`, `results-crude-zones-3m.txt` (same `/tmp/sbt` setup as above). Long: a green 3min candle rejects a 3min demand
zone that overlaps a 15min demand zone price has reached (short mirrored); stop beyond the zone less 0.5 ATR; app trailing; flat at
22:50. All four versions lost over 94 days: nested zones -2,447 points (222 trades, 28% winners), -1,639 with the 15min trend
agreeing, 15min zone alone -2,200 and -2,752. "Rejects" and "inside" are definitions chosen here.

## Stock futures OI build-up, held 5 to 15 days

`stock_oi_fetch.py`, `stock_oi_test.py`, `results-stock-oi.txt`. 215 F&O stocks, January 2024 to December 2026. Dhan's daily history
for the three monthly futures ids returns the near, next and far month series back through earlier expiries; their OI is summed.
Signal at the close (price and total OI, OI rise at least 1 deviation), entry next open, compared with the average F&O stock.

- Long build-up: no edge (excess -0.12% to -0.33%; right less often than any stock).
- Short build-up: a small edge in both halves. 5 days: excess +0.21%, 52.6% right (any stock 50.3%), t=2.0. Two days running:
  stayed within 3% against 82.0% (any 77.4%). Weak: the best of twelve tests, and no option prices, spread or charges.

Limits: today's F&O stocks only; the 3% distance is not scaled to each stock's volatility (the OI filter may simply pick calmer
stocks; not checked).

To run: build `/tmp/sbt/futstk.csv` from Dhan's scrip master (NSE `FUTSTK` rows), run the fetch, export
`symbol,bar_date,open,close` of `market_data.equity_daily_bar` to `/tmp/sbt/bars.csv`, then run the test.

### Volatility check

`stock_oi_vol.py`, `results-stock-oi-vol.txt`. Distances in each stock's own 20-day deviation times sqrt(days), each signal compared
with all F&O stocks on the same day. The short build-up picks were calmer than typical (mean volatility rank 0.43), which explains
most of the "not 3% against" gain: against moves of 0.5 or 1 deviation the edge is -0.1 to +2.4 points, none significant. Long
build-up is slightly worse than any stock. Not worth building spreads on.

### Two days in the same direction

`stock_oi_pairs.py`, `results-stock-oi-pairs.txt`. Every order of short build-up / long unwinding on two down days (and long build-up
/ short covering on two up days), no OI size filter, expiry days left out, volatility-scaled against all stocks on the same day.
No combination has an edge: -1.4 to +1.1 points, all t within +/-1.1.
