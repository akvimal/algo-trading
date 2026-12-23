# Backtests, 2026-12-23 (NIFTY, past year)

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
