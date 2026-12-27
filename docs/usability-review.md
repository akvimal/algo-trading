# Web app usability review (26 Dec 2026)

Scope: `systems/web/frontend` on the local dev stack, desktop width, Stocks & F&O account, market closed. Comparisons with other
products (TradingView, Zerodha Kite, Dhan, Sensibull, TradeZella, Tradervue) come from general knowledge, not a fresh check of them.

**Not reviewed:** phone width (the browser window would not shrink), live-market behaviour, placing or closing a trade, open positions
(there were none), Scan's Custom / Watchlist / Saved reads tabs, Markets' News / Calendar, Learn's Lessons, the strategy editor,
Welcome/onboarding.

Priority: **P1** affects money decisions or trust, **P2** daily friction, **P3** polish. Size: S / M / L.

## The short version

The app's strength is one many trading apps lack: it enforces a process (study, plan, trade, review). Its weakness is that it reads
like a long document rather than a trading tool: one narrow column, much explanatory text, little at-a-glance information, and no
persistent view of money and risk.

| # | Improvement | Priority | Size |
|---|---|---|---|
| 1 | One discipline score, or two clearly different names | P1 | S |
| 2 | Persistent status bar: index prices, day P&L, open risk, loss limit used, data feed and token state, paper/live | P1 | M |
| 3 | Trade history shows contract, quantity, entry, exit, R multiple | P1 | M |
| 4 | Trade ticket shown by default, order button always on screen, costs and margin before placing | P1 | M |
| 5 | Use the full desktop width: dense sortable tables instead of cards in one column | P2 | L |
| 6 | Global symbol search with a keyboard shortcut; symbol clicks open the chart everywhere | P2 | M |
| 7 | Inbox: group by severity, collapse long messages, separate operator noise from trading alerts | P2 | M |
| 8 | Move daily tools out of "More" | P2 | S |

## Across all pages

- **No persistent market or account context.** Kite and Dhan keep index prices on every screen. Here you go to Today or Markets.
- **Width.** At 1568 px most pages use under half. Scan shows about two stocks per screen out of 216.
- **Explanations are always on.** Fine in Guided mode; in Pro mode put them behind an info icon.
- **Counts that differ without saying why:** Performance shows 5 trades, History lists 9 rows, the live-trading check counts 1.
- **Keyboard.** A quick code search found no shortcuts for symbol search, buy/sell or switching charts.
- **Navigation is icon-only** when collapsed. Add tooltips or short labels.

## Page by page

### Today (`/`)
- Add a "right now" strip: NIFTY, BANKNIFTY, VIX, market open/closed with countdown, next event (expiry, holiday, data release).
- "Your last sessions" mixes 23 Dec with mid-October and most cells are "not reviewed". Make each cell open that day's review.
- "Bot, last sessions" is three full-width red bars for one day. Show the amount and what failed.
- The account cards' flat green lines carry little information and sit beside negative returns. Scale them or drop them.
- "Today ₹0" repeats on every card. Show day change only when there is activity.
- Put "needs attention" first: expiring token, failed job, unreviewed trades. Today these are only in the Inbox.

### Scan (`/scan`)
- Offer a table view with sortable columns (LTP, %, call OI change, put OI change, PCR, zone). Keep cards for phones.
- Filters push results below the fold. Collapse them into a bar with removable chips and saved presets (TradingView, Chartink).
- The three card icons have no visible labels. Add tooltips and make the symbol open the chart.
- The data is 24 Dec while the date is 26 Dec (25 Dec was a holiday). Say "latest session" so it does not look stale.
- Add export and "alert me when a stock enters this filter".

### Trade (`/trade`)
- The ticket was hidden in this layout, leaving an empty panel with "turn it back on from Layers". Make that text a button.
- Both charts were NIFTY 3m. A second pane should default to a higher timeframe or the option.
- The ticket is taller than the screen, so the Buy button is below the fold. Pin it, with risk and reward, at the bottom.
- Before the order, show margin needed, estimated charges, quantity in units, premium, and a payoff sketch for spreads
  (Sensibull). "Size by the server" should show the actual number.
- Stop and target start empty. Offer one-click suggestions from the nearest zone or an ATR multiple.
- Add an option chain (strike, LTP, OI, OI change) with buy/sell on the row. This is likely the biggest gap against Indian F&O apps.
- Add a positions strip under the charts with live P&L and one-click exit (check what shows when a position is open).
- The OHLC line overlaps a zone box. "Changing · ADX 20" needs a tooltip.

### Portfolio (`/portfolio`)
- History rows show symbol, side, "options", time, exit reason, costs and P&L. Add strike, expiry, CE/PE, quantity, average entry
  and exit, holding time, R multiple (some may be in the row's detail view, not opened here).
- Add date range, symbol and result filters, a running total, and CSV export.
- Two ₹0 trades are unexplained.
- The empty Positions state should link to Trade.

### Performance (`/performance`)
- **Discipline shows 67 (Today, Review) but 7 in "Graduation to live trading" (Overview, Learn).** Probably different trade sets;
  one name for both undermines trust in either.
- The equity chart has no value axis and ends in a cliff with no explanation. Let a point open that day's trades.
- Add the usual journal views: P&L calendar, breakdown by setup, weekday, hour and holding time, R distribution (TradeZella,
  Tradervue). "Costs and setups" was not opened, so some may exist.
- With 5 trades, profit factor 10.12 is noise. Mark stats as "too few trades" below a threshold.
- "1 trades / 30 trades" should read "1 of 30 trades".
- "Recent fills" sits beside stats that appear to exclude some of them. Label bot and manual.

### Markets (`/markets`)
- Opened on Crypto while the account in view elsewhere was Stocks & F&O. Follow the last used market.
- Add sector heatmap, advances/declines, gainers and losers, FII/DII, India VIX trend.
- The brief is one narrow card. News and calendar could sit beside it on desktop.

### Learn (`/learn`)
- Clear and well structured. Fix the discipline number (above).
- "4 closed trades were closed without costs, so they are not counted" deserves a link to those trades.
- Show the next step in context (on the ticket), not only here.

### More (`/more`)
- It mixes preferences with daily tools. Strategies, Alerts, Notes and Mover plans deserve a place in the main navigation.
  Experience and Markets belong in Settings, which already has its own sidebar icon.

### Inbox
- 48 unread and a "9+" badge stop meaning anything. Badge only items that need action.
- Long pre-market reports expand in full. Show two lines, then expand.
- There are source filters already; add a Trading / Reports / System split, and an action on each system item
  ("Set token", "Open job").

### Alerts
- Show existing alerts before the form. Fill the symbol from a search, with the live price beside the price box.
- Add percent-move, indicator and OI alerts, and "add alert" from any symbol row and chart.

### Notes
- Good: notes keep the market state. The Telegram channel card takes the top of the page; move it to Settings.
- Show a small chart snapshot with each note.

### Strategies
- Two "Auto-trade: NSE:NIFTY" entries and one BANKNIFTY look alike. Show what differs, plus P&L, win rate and last signal per card.
- "Go live" is the primary button beside "Edit". It should confirm what will happen and say paper or real (not clicked here).
- The "Re-enter now" checkbox needs a line of explanation.

### Mover plans
- Every visible row says "Waiting for entry" with no current price. Add LTP, distance to entry, reward:risk and age; sort by distance.
- Add a mini chart with entry, stop and target, and totals for closed trades.

### Swing shadow, Setup watcher, Jobs, AI models, Holidays
- Operator tools. Group them under "Admin" or "Research".
- Jobs: link the "needs a look" warning to the error and put failed jobs first.
- Watcher: put today's state first and group repeated log lines.
- Swing shadow: lead with the conclusion (would-take against turned-away) and say how many samples are needed.

### Settings
- Well labelled. Show a worked example beside sizing ("₹50,000 capital, 1% risk, 10-point stop = N lots").

## Suggested order

1. Trust fixes: discipline score, trade counts, history columns (#1, #3).
2. Trading screen: ticket, pinned order button, positions strip (#4), then the status bar (#2).
3. Desktop layout and tables (#5), starting with Scan and Portfolio.
4. Option chain and journal analytics, the two largest feature gaps.
