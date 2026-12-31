import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/http";
import { AnalysisPanel } from "../components/AnalysisPanel";
import { SavedReads } from "../components/SavedReads";
import { FilterBar, type ActiveFilter } from "../components/FilterBar";
import { PresetBar } from "../components/PresetBar";
import { StockActions } from "../components/StockActions";
import { WatchlistView } from "../components/WatchlistView";
import { createCustomScreen, deleteCustomScreen, listCustomScreens, previewCustomScreen, runCustomScreen, updateCustomScreen } from "../api/customScreens";
import type { Activity, ZoneScan, ZoneScanRow, Buildup, CustomScreen, CustomScreenRunResult, OiBuildup, OiRow, Proximity, Regime, Screener, ScreenerRow } from "../api/types";
import { Empty, ErrorNotice, Signed, Skeleton } from "../components/bits";
import { TextField } from "../components/Field";
import { Sparkline } from "../components/Sparkline";
import { formatDay, formatPct, formatPrice } from "../format";
import { useResource } from "../hooks/useResource";
import { ChartIcon, HistoryIcon, TradeIcon } from "../chart/icons";
import { ScanChartPanel } from "./ScanChartPanel";
import { TRADE_FILTER_OPTIONS, matchesTradeFilter, statusOf, useTradeStatus, type TradeFilter, type TradeStatus } from "./scanTradeStatus";
import {
  BUILDUP_HELP, BUILDUP_LABEL, DEFAULT_MIN_SHIFT, ACTIVITY_HELP, ACTIVITY_LABEL, ACTIVITY_ORDER, REVERSAL_LABEL, REVERSAL_MIN_OI_PCT, REVERSAL_PRIOR_DAYS, REVERSAL_SPIKE_MULT, reversalHelp, reversalWatch, SIDE_HELP, activityIsBullish, sideActivity, type OptionSide, MIN_OI_CHANGE_PCT, MIN_PRICE_MOVE_PCT, OI_DEFAULTS, OI_SIGNAL_HELP, OI_SIGNAL_LABEL, PAGE, PROXIMITY_LABEL, QUADRANT_SIGNALS, REGIME_LABEL, SCREENER_DEFAULTS, compactCount, filterOi, filterScreener, isQuadrantSignal, oiDays, oiQuadrant, oiSignal, oiWindowChange, totalOiChangePct, fullTradeLink, oiTradeLink, defaultViewFromOi, visible,
  UNIVERSES, UNIVERSE_LABEL, haveLiquidity, sizeLabel, universeCounts, ZONE_TIER_HELP, zonePlace, zoneTrends, type OiFilters, type OiSignal, type OiSort, type RsCut, type ScreenerFilters, type ScreenerSort, type ZoneFilter,
} from "./scanModel";
import {
  EMPTY_FORM, EXAMPLE_CONDITIONS, INDEX_OPTIONS, defToForm, filterSummary, formToDef, sortScreens, usesIntraday, validateForm, type CustomScreenForm,
} from "./customScreenModel";
import { downloadCsv, matchesCsv, oiCsv, screenerCsv } from "./scanExtras";

const TABS = [
  { id: "oi", label: "OI buildup" },
  { id: "screener", label: "Screener" },
  { id: "custom", label: "Custom" },
  { id: "watchlist", label: "Watchlist" },
  { id: "reads", label: "Saved reads" },
] as const;
type TabId = (typeof TABS)[number]["id"];
const parseTab = (v: string | null): TabId => (TABS.some((t) => t.id === v) ? (v as TabId) : "oi");

export function ScanPage() {
  const [params, setParams] = useSearchParams();
  const tab = parseTab(params.get("tab"));
  return (
    <div className="stack">
      <h1>Scan</h1>
      <p className="dim" style={{ margin: 0 }}>End-of-day scans of NSE stocks and F&amp;O.</p>
      <div className="chips" role="tablist" aria-label="Scans">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setParams({ tab: t.id }, { replace: true })}>
            {t.label}
          </button>
        ))}
      </div>
      {tab === "oi" ? <OiScan /> : tab === "screener" ? <ScreenerScan /> : tab === "watchlist" ? <WatchlistView /> : tab === "reads" ? <SavedReads /> : <CustomScreenScan />}
      <p className="faint" style={{ fontSize: 12 }}>
        End-of-day readings for information only. They are not recommendations to buy or sell. Live OI and the Weekly Advisor aren't available here yet.
      </p>
    </div>
  );
}

function Select<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (v: T) => void; options: { value: T; label: string }[] }) {
  return (
    <label className="select-field">
      <span className="dim">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value as T)}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

/** The chip for a dropdown that is filtering, or nothing while it is at its "show everything" value. */
function chipFor<T extends string>(label: string, value: T, off: T, options: { value: T; label: string }[], clear: () => void): ActiveFilter[] {
  return value === off ? [] : [{ label, value: options.find((o) => o.value === value)?.label ?? value, clear }];
}

function SearchBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <label className="select-field" style={{ flex: "1 1 160px" }}>
      <span className="dim">Search a symbol</span>
      <input type="search" value={value} placeholder="e.g. RELIANCE" onChange={(e) => onChange(e.target.value)} autoComplete="off" />
    </label>
  );
}

/** Shows a page at a time; a new filter starts back at the first page. */
function useShown(resetKey: string): [number, () => void] {
  const [shown, setShown] = useState(PAGE);
  useEffect(() => setShown(PAGE), [resetKey]);
  return [shown, () => setShown((n) => n + PAGE)];
}

const sideOptions = [{ value: "all" as const, label: "All" }, ...ACTIVITY_ORDER.map((a) => ({ value: a, label: ACTIVITY_LABEL[a] }))];

const SCAN_VIEW = "scan.oi.view";
const OI_COLUMNS: { label: string; sort: OiSort; value: (r: OiRow) => number | null }[] = [
  { label: "Price chg", sort: "price", value: (r) => r.price_change_pct },
  { label: "Call OI chg", sort: "call_oi", value: (r) => r.call_oi_change_pct },
  { label: "Put OI chg", sort: "put_oi", value: (r) => r.put_oi_change_pct },
];

function OiTable({ rows, sort, onSort }: { rows: OiRow[]; sort: OiSort; onSort: (s: OiSort) => void }) {
  const head = (label: string, key: OiSort) => (
    <th aria-sort={sort === key ? (key === "symbol" ? "ascending" : "descending") : undefined}>
      <button className="link-btn" onClick={() => onSort(key)}>
        {label}
        {sort === key ? (key === "symbol" ? " ↑" : " ↓") : ""}
      </button>
    </th>
  );
  return (
    <div className="card table-scroll" data-testid="oi-table">
      <table className="t">
        <thead>
          <tr>
            {head("Symbol", "symbol")}
            <th>Price</th>
            {OI_COLUMNS.map((c) => (
              <Fragment key={c.sort}>{head(c.label, c.sort)}</Fragment>
            ))}
            {head("Put/call", "pcr")}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.symbol}>
              <td>
                <Link to={`/trade?symbol=${encodeURIComponent(r.symbol)}&segment=NSE`}>{r.symbol}</Link>
              </td>
              <td className="num">{formatPrice(r.spot_price)}</td>
              {OI_COLUMNS.map((c) => (
                <td key={c.sort}>
                  <Signed value={c.value(r)} text={formatPct(c.value(r), 1, true)} />
                </td>
              ))}
              <td className="num">{r.pcr == null ? "–" : r.pcr.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OiScan() {
  const data = useResource(() => api<OiBuildup>("marketData", "/oi-buildup?history_days=10"), []);
  const [f, setF] = useState<OiFilters>(OI_DEFAULTS);
  // The nightly zone scan is a separate read: if it is missing or fails the OI list works exactly as before, just without the zone filter's matches.
  const zoneScan = useResource(() => api<ZoneScan>("marketData", "/zone-scan"), []);
  const zones = useMemo(() => Object.fromEntries((zoneScan.data?.rows ?? []).map((z) => [z.symbol, z])) as Record<string, ZoneScanRow>, [zoneScan.data]);
  const trades = useTradeStatus();
  const [tradeFilter, setTradeFilter] = useState<TradeFilter>("any");
  const rows = data.data ? filterOi(data.data.rows, f, zones).filter((r) => matchesTradeFilter(statusOf(trades.map, r.symbol), tradeFilter)) : [];
  const [shown, more] = useShown(JSON.stringify(f) + tradeFilter);
  // Only one card's chart is open at a time - it is a live quote socket, so this bounds the page to one.
  // Placing a trade is the Trade page's job: a card's trade icon links there.
  const [expanded, setExpanded] = useState<string | null>(null);

  // A table shows many stocks at once; cards carry the history and chart. The choice is remembered.
  const [table, setTable] = useState(() => localStorage.getItem(SCAN_VIEW) === "table");
  const chooseView = (next: boolean) => {
    localStorage.setItem(SCAN_VIEW, next ? "table" : "cards");
    setTable(next);
  };

  const zoneOptions: { value: ZoneFilter; label: string }[] = [
    { value: "all", label: "Any stock" },
    { value: "shortlist", label: "Shortlist (tier A and B)" },
    { value: "any", label: "Any zone (A, B and C)" },
  ];
  const setZone = (zone: ZoneFilter) => setF({ ...f, zone, sort: zone === "all" ? (f.sort === "zone" ? "call_oi" : f.sort) : "zone" });

  return (
    <div className="stack">
      <div className="oi-signal">
        <div className="chips" role="group" aria-label="Signal">
          {(["all", ...QUADRANT_SIGNALS, "strong_bull", "strong_bear", "reversal"] as OiSignal[]).map((s) => (
            <button
              key={s}
              aria-pressed={f.signal === s}
              title={s === "all" ? "Every stock, whatever it shows" : isQuadrantSignal(s) ? `${BUILDUP_LABEL[s]}: ${BUILDUP_HELP[s]}` : OI_SIGNAL_HELP[s]}
              // a list of shifts is read biggest first
              onClick={() =>
                setF({
                  ...f,
                  signal: s,
                  sort: s === "all" ? (f.sort === "strength" || f.sort === "oi_total" ? "call_oi" : f.sort) : isQuadrantSignal(s) ? "oi_total" : "strength",
                })
              }
            >
              {s === "all" ? "All stocks" : isQuadrantSignal(s) ? BUILDUP_LABEL[s] : `★ ${OI_SIGNAL_LABEL[s]}`}
            </button>
          ))}
        </div>
        {(f.signal === "strong_bull" || f.signal === "strong_bear") && (
          <label className="select-field oi-shift">
            <span className="dim">Both sides up at least (%)</span>
            <input
              type="number"
              inputMode="decimal"
              min={0}
              max={1000}
              step={1}
              value={Number.isFinite(f.minShift) ? f.minShift : ""}
              onChange={(e) => setF({ ...f, minShift: e.target.value === "" ? 0 : Math.max(0, Number(e.target.value)) })}
            />
          </label>
        )}
      </div>
      {isQuadrantSignal(f.signal) && (
        <p className="faint" style={{ margin: 0, fontSize: 12 }} data-testid="oi-signal-help">
          {BUILDUP_LABEL[f.signal]}: {BUILDUP_HELP[f.signal]}. Counts when the price moved at least {MIN_PRICE_MOVE_PCT}% and total open interest (calls plus puts) changed at least {MIN_OI_CHANGE_PCT}%, the
          biggest OI change first. It describes today's option chain; it is not a prediction.
        </p>
      )}
      {(f.signal === "strong_bull" || f.signal === "strong_bear") && (
        <p className="faint" style={{ margin: 0, fontSize: 12 }} data-testid="oi-signal-help">
          {OI_SIGNAL_HELP[f.signal]} Both call and put open interest grew by at least {f.minShift}%. It describes today's option chain; it is not a prediction.
        </p>
      )}
      <div className="filters">
        <SearchBox value={f.search} onChange={(search) => setF({ ...f, search })} />
        <Select<OiSort>
          label="Sort by"
          value={f.sort}
          onChange={(sort) => setF({ ...f, sort })}
          options={[
            { value: "call_oi", label: "Call OI change" },
            { value: "put_oi", label: "Put OI change" },
            { value: "pcr", label: "Put/call ratio" },
            { value: "price", label: "Price change" },
            { value: "strength", label: "Size of the shift" },
            { value: "oi_total", label: "Total OI change" },
            { value: "zone", label: "Zone: best tier first" },
            { value: "symbol", label: "Symbol A to Z" },
          ]}
        />
      </div>
      <FilterBar
        active={[
          ...chipFor("At a zone", f.zone, "all", zoneOptions, () => setZone("all")),
          ...chipFor("Call side", f.call, "all", sideOptions, () => setF({ ...f, call: "all" })),
          ...chipFor("Put side", f.put, "all", sideOptions, () => setF({ ...f, put: "all" })),
          ...chipFor("My trades", tradeFilter, "any", TRADE_FILTER_OPTIONS, () => setTradeFilter("any")),
        ]}
        onClearAll={() => {
          setF({ ...f, call: "all", put: "all", zone: "all", sort: f.sort === "zone" ? "call_oi" : f.sort });
          setTradeFilter("any");
        }}
      >
        <Select<ZoneFilter>
          label="At a zone"
          value={f.zone}
          onChange={setZone}
          options={zoneOptions}
        />
        <Select label="Call side" value={f.call} onChange={(call) => setF({ ...f, call })} options={sideOptions} />
        <Select label="Put side" value={f.put} onChange={(put) => setF({ ...f, put })} options={sideOptions} />
        <Select<TradeFilter> label="My trades" value={tradeFilter} onChange={setTradeFilter} options={TRADE_FILTER_OPTIONS} />
      </FilterBar>
      <PresetBar storageKey="scan.presets.oi" defaults={OI_DEFAULTS} filters={f} trade={tradeFilter} onApply={(filters, trade) => { setF(filters); setTradeFilter(trade); }} />
      {f.zone !== "all" && (
        <p className="faint" style={{ margin: 0, fontSize: 12 }} data-testid="zone-help">
          {zoneScan.error
            ? "The zone scan could not be loaded, so no stock matches."
            : zoneScan.data?.snapshot_date
              ? `Zones from the nightly scan of ${formatDay(zoneScan.data.snapshot_date)}: an untested demand or supply zone on the daily chart, with the weekly chart and open interest as support. It describes where price sits; it is not a prediction.${data.data && data.data.snapshot_date !== zoneScan.data.snapshot_date ? ` The open interest on the cards is from ${formatDay(data.data.snapshot_date)}, so a tier may not match it.` : ""}`
              : "The nightly zone scan has not run yet."}
        </p>
      )}
      {data.loading && <Skeleton lines={6} />}
      {data.error && <ErrorNotice error={data.error} onRetry={data.reload} />}
      {data.data && (
        <>
          <p className="dim" style={{ margin: 0 }}>
            End-of-day snapshot for {formatDay(data.data.snapshot_date)}, compared with the previous trading day. {rows.length} of {data.data.rows.length} stocks.
          </p>
          <details className="legend">
            <summary>What do these mean?</summary>
            {(Object.keys(BUILDUP_LABEL) as Buildup[]).map((b) => (
              <div key={b}>
                <strong>{BUILDUP_LABEL[b]}</strong>: {BUILDUP_HELP[b]}.
              </div>
            ))}
            <div>
              <strong>Call side and put side</strong> read each side's open interest against the stock's price. A put whose open interest grew as the stock rose was most likely written (a floor forming), not bought,
              so it reads "Put writing"; a call whose open interest grew as the stock fell reads "Call writing" (a ceiling). From the nightly snapshot of 14 Oct on, the reading comes from the option's own price (up with rising open interest is buying, down is writing). Earlier days are worked out from the stock's price instead, which is the likelier reading but not a certainty; those carry a * (hover for the reasoning).
            </div>
            <div>
              <strong>Put/call ratio</strong>: put open interest divided by call open interest. Above 1 means more puts are open than calls.
            </div>
            <div>
              <strong>The four boxes</strong> compare the price move with the change in total open interest (calls plus puts): long buildup and short covering are the bullish pair, short
              buildup and long unwinding the bearish pair. A stock counts when the price moved at least {MIN_PRICE_MOVE_PCT}% and total OI changed at least {MIN_OI_CHANGE_PCT}%.
            </div>
            <div>
              <strong>At a zone</strong>: the nightly scan reads each F&O stock's daily and weekly chart for an untested demand or supply zone that price is inside or within one day's range of, and not against the
              daily trend. {ZONE_TIER_HELP.A} {ZONE_TIER_HELP.B} {ZONE_TIER_HELP.C} Zones are a judgment drawn from price history, not a signal.
            </div>
            <div>
              <strong>Early reversal</strong>: {OI_SIGNAL_HELP.reversal} It needs the last {REVERSAL_PRIOR_DAYS} days to lean one way, a jump of at least {REVERSAL_MIN_OI_PCT}% on the other side that is
              also {REVERSAL_SPIKE_MULT}x its usual move, and {REVERSAL_PRIOR_DAYS + 2} consecutive snapshot days (a missing day, or the days around a monthly expiry, are skipped).
            </div>
            <div>
              <strong>Strong bullish</strong>: {OI_SIGNAL_HELP.strong_bull} <strong>Strong bearish</strong>: {OI_SIGNAL_HELP.strong_bear} A shift counts only when open interest
              grew by at least {DEFAULT_MIN_SHIFT}% (you can change it) on both sides.
            </div>
          </details>
          {data.data.rows.length === 0 ? (
            <Empty title="No snapshot yet">The end-of-day scan has not run yet. Check back after the market closes.</Empty>
          ) : rows.length === 0 ? (
            <Empty title="No stocks match">Try clearing a filter.</Empty>
          ) : (
            <>
              <div className="chips" role="group" aria-label="Layout">
                <button aria-pressed={!table} onClick={() => chooseView(false)}>
                  Cards
                </button>
                <button aria-pressed={table} onClick={() => chooseView(true)}>
                  Table
                </button>
                <button onClick={() => downloadCsv(`oi-scan-${data.data!.snapshot_date}.csv`, oiCsv(rows, zones, data.data!.snapshot_date))}>Export CSV ({rows.length})</button>
              </div>
              {table ? (
                <OiTable rows={visible(rows, shown)} sort={f.sort} onSort={(sort) => setF({ ...f, sort })} />
              ) : (
              <div className="stack" data-testid="oi-list">
                {visible(rows, shown).map((r) => (
                  <OiCard
                    key={r.symbol}
                    row={r}
                    zone={zones[r.symbol]}
                    minShift={f.minShift}
                    trade={statusOf(trades.map, r.symbol)}
                    expanded={expanded === r.symbol}
                    onToggle={() => setExpanded((cur) => (cur === r.symbol ? null : r.symbol))}
                  />
                ))}
              </div>
              )}
              {shown < rows.length && (
                <button className="btn" onClick={more}>
                  Show more ({rows.length - shown} left)
                </button>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

/** One side's reading: measured from the option's own price when recorded, else the likelier one worked out from the stock's price (says so on hover). */
function ActivityPill({ activity, buildup, side }: { activity?: Activity | null; buildup: Buildup | null; side: OptionSide }) {
  const read = sideActivity(side, activity, buildup);
  if (!read) return null;
  const help = read.measured
    ? ACTIVITY_HELP[side][read.activity]
    : `Likely: ${SIDE_HELP[side][buildup!]}. Worked out from the stock's price; days recorded from now on are measured from the option's own price.`;
  return (
    <span className={`pill ${activityIsBullish(side, read.activity) ? "up" : "dn"}`} title={help}>
      {ACTIVITY_LABEL[read.activity]}
      {!read.measured && <span aria-hidden="true">*</span>}
    </span>
  );
}

/** The last five days of call and put OI change for one stock, newest first, each against the day before it. */
const SCAN_ICONS = { history: HistoryIcon, chart: ChartIcon } as const;

/** The History / Chart / Trade toggles on a result card: an icon, with the word kept as its accessible name and tooltip. */
function ScanIconButton({ kind, open, onClick }: { kind: keyof typeof SCAN_ICONS; open: boolean; onClick: () => void }) {
  const Icon = SCAN_ICONS[kind];
  const label = open ? `Close ${kind}` : kind[0].toUpperCase() + kind.slice(1);
  return (
    <button className="link-btn icon-only" aria-expanded={open} aria-label={label} title={label} onClick={onClick}>
      <Icon />
    </button>
  );
}

/** The trade icon: straight to the Trade page for this stock, where a spot, option or spread order is placed. */
function ScanTradeLink({ symbol, oiView }: { symbol: string; oiView?: "BUY" | "SELL" }) {
  return (
    <Link className="link-btn icon-only" to={oiView ? oiTradeLink(symbol, oiView) : fullTradeLink(symbol)} target="_blank" rel="noopener noreferrer" aria-label="Trade" title="Trade (opens the Trade page in a new tab)">
      <TradeIcon />
    </Link>
  );
}

/** Marks a result that already has something on it, so it is not traded twice by accident. */
function TradePills({ s }: { s: TradeStatus }) {
  if (s.open === 0 && s.waiting === 0) return null;
  return (
    <span data-testid="trade-status">
      {s.open > 0 && (
        <span className="pill pill-small up" style={{ marginLeft: 8 }} title="You have an open trade on this stock" data-testid="trade-open-badge">
          Open trade{s.open > 1 ? ` ×${s.open}` : ""}
        </span>
      )}
      {s.waiting > 0 && (
        <span className="pill pill-small" style={{ marginLeft: 8 }} title="You have an order waiting for its price on this stock" data-testid="trade-waiting-badge">
          Waiting order{s.waiting > 1 ? ` ×${s.waiting}` : ""}
        </span>
      )}
    </span>
  );
}

function OiHistory({ row }: { row: OiRow }) {
  const days = oiDays(row.history, 5);
  const window = oiWindowChange(row.history, 5);
  if (days.length === 0) {
    return (
      <p className="dim" style={{ margin: 0 }} data-testid="oi-history">
        Not enough history yet: the end-of-day scan keeps one snapshot a day, so a change needs two.
      </p>
    );
  }
  return (
    <div className="oi-history" data-testid="oi-history">
      <table>
        <caption className="sr-only">Last {days.length} days of open interest change for {row.symbol}</caption>
        <thead>
          <tr>
            <th scope="col">Day</th>
            <th scope="col">Price</th>
            <th scope="col">Call OI</th>
            <th scope="col">Put OI</th>
            <th scope="col">PCR</th>
          </tr>
        </thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.date}>
              <th scope="row">{formatDay(d.date)}</th>
              <td>
                <Signed value={d.pricePct} text={formatPct(d.pricePct, 2, true)} />
              </td>
              <td>
                <Signed value={d.callPct} text={formatPct(d.callPct, 1, true)} /> <ActivityPill activity={d.callActivity} buildup={d.callBuildup} side="call" />
              </td>
              <td>
                <Signed value={d.putPct} text={formatPct(d.putPct, 1, true)} /> <ActivityPill activity={d.putActivity} buildup={d.putBuildup} side="put" />
              </td>
              <td className="num">{d.pcr == null ? "–" : d.pcr.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {window.from && (
        <p className="dim" style={{ margin: "6px 0 0" }}>
          Since {formatDay(window.from)}: call OI <Signed value={window.callPct} text={formatPct(window.callPct, 1, true)} />, put OI{" "}
          <Signed value={window.putPct} text={formatPct(window.putPct, 1, true)} />.
        </p>
      )}
    </div>
  );
}

function ZoneLine({ z }: { z: ZoneScanRow }) {
  return (
    <div className="row" data-testid="zone-line">
      <span>
        <span className={`pill pill-small ${z.zone_kind === "demand" ? "up" : "dn"}`} title={ZONE_TIER_HELP[z.tier]} data-testid="zone-badge">
          Tier {z.tier} · {z.zone_kind === "demand" ? "Demand" : "Supply"}
        </span>{" "}
        <span className="dim">{zonePlace(z)}</span>
      </span>
      <span className="faint num" style={{ fontSize: 12 }} title="The zone's edges, and the trend on each chart">
        {formatPrice(Math.min(z.zone_proximal, z.zone_distal))} to {formatPrice(Math.max(z.zone_proximal, z.zone_distal))} · {zoneTrends(z)}
      </span>
    </div>
  );
}

function OiCard({
  row: r,
  zone,
  minShift,
  trade,
  expanded,
  onToggle,
}: {
  row: OiRow;
  zone?: ZoneScanRow;
  minShift: number;
  trade: TradeStatus;
  expanded: boolean;
  onToggle: () => void;
}) {
  const [historyOpen, setHistoryOpen] = useState(false);
  return (
    <div className="card scan-card" data-testid="oi-card">
      <div className="row">
        <strong>
          {r.symbol}
          <StockActions symbol={r.symbol} />
          <TradePills s={trade} />
          {(() => {
            const signal = oiSignal(r, minShift);
            return signal ? (
              <span className={`pill pill-small ${signal === "strong_bull" ? "up" : "dn"}`} title={OI_SIGNAL_HELP[signal]} data-testid="oi-signal-badge" style={{ marginLeft: 8 }}>
                ★ {OI_SIGNAL_LABEL[signal]}
              </span>
            ) : null;
          })()}
          {(() => {
            const rev = reversalWatch(r);
            return rev ? (
              <span className={`pill pill-small ${rev.direction === "up" ? "up" : "dn"}`} title={reversalHelp(rev)} data-testid="oi-reversal-badge" style={{ marginLeft: 8 }}>
                {REVERSAL_LABEL[rev.direction]}
              </span>
            ) : null;
          })()}
          {(() => {
            const q = oiQuadrant(r);
            const total = totalOiChangePct(r);
            return q ? (
              <span className={`pill pill-small ${q === "long_buildup" || q === "short_covering" ? "up" : "dn"}`} title={`${BUILDUP_HELP[q]}. Total OI ${formatPct(total, 1, true)}.`} data-testid="oi-quadrant-badge" style={{ marginLeft: 8 }}>
                {BUILDUP_LABEL[q]} · OI {formatPct(total, 1, true)}
              </span>
            ) : null;
          })()}
        </strong>
        <span>
          <span className="num">{r.spot_price == null ? "–" : formatPrice(r.spot_price)}</span>{" "}
          <Signed value={r.price_change_pct} text={formatPct(r.price_change_pct, 2, true)} />
        </span>
      </div>
      <div className="pair">
        <div>
          <div className="dim">Call OI {compactCount(r.total_call_oi)}</div>
          <Signed value={r.call_oi_change_pct} text={formatPct(r.call_oi_change_pct, 1, true)} /> <ActivityPill activity={r.call_activity} buildup={r.call_buildup} side="call" />
        </div>
        <div>
          <div className="dim">Put OI {compactCount(r.total_put_oi)}</div>
          <Signed value={r.put_oi_change_pct} text={formatPct(r.put_oi_change_pct, 1, true)} /> <ActivityPill activity={r.put_activity} buildup={r.put_buildup} side="put" />
        </div>
      </div>
      {zone && <ZoneLine z={zone} />}
      <div className="row">
        <span className="dim">
          Put/call ratio <span className="num">{r.pcr == null ? "–" : r.pcr.toFixed(2)}</span>
        </span>
        <span className="field-actions">
          <ScanIconButton kind="history" open={historyOpen} onClick={() => setHistoryOpen((v) => !v)} />
          <ScanIconButton kind="chart" open={expanded} onClick={onToggle} />
          <ScanTradeLink symbol={r.symbol} oiView={defaultViewFromOi(r)} />
        </span>
      </div>
      {historyOpen && <OiHistory row={r} />}
      {expanded && (
        <>
          <ScanChartPanel exchange={r.exchange} symbol={r.symbol} />
          <AnalysisPanel symbol={r.symbol} />
        </>
      )}
    </div>
  );
}

const regimeOptions = [{ value: "all" as const, label: "All" }, ...(Object.keys(REGIME_LABEL) as Regime[]).map((r) => ({ value: r, label: REGIME_LABEL[r] }))];
const proximityOptions = [{ value: "all" as const, label: "All" }, ...(Object.keys(PROXIMITY_LABEL) as Proximity[]).map((p) => ({ value: p, label: PROXIMITY_LABEL[p] }))];

function ScreenerScan() {
  const data = useResource(() => api<Screener>("marketData", "/equity-screener?history_days=10"), []);
  const [f, setF] = useState<ScreenerFilters>(SCREENER_DEFAULTS);
  const trades = useTradeStatus();
  const [tradeFilter, setTradeFilter] = useState<TradeFilter>("any");
  const rows = data.data ? filterScreener(data.data.rows, f).filter((r) => matchesTradeFilter(statusOf(trades.map, r.symbol), tradeFilter)) : [];
  const [shown, more] = useShown(JSON.stringify(f) + tradeFilter);
  // Same one-at-a-time inline chart as OI buildup (see OiScan).
  const [expanded, setExpanded] = useState<string | null>(null);

  const counts = data.data ? universeCounts(data.data.rows, f.liquid) : null;
  const liquidityKnown = data.data ? haveLiquidity(data.data.rows) : true;

  const rsOptions: { value: RsCut; label: string }[] = [
    { value: "any", label: "Any" },
    { value: "10", label: "Top 10%" },
    { value: "20", label: "Top 20%" },
    { value: "40", label: "Top 40%" },
  ];
  const setRs = (rs: RsCut) => setF({ ...f, rs, sort: rs === "any" ? (f.sort === "rs" ? "d5" : f.sort) : "rs" });

  return (
    <div className="stack">
      <div className="oi-signal">
        <div className="chips" role="group" aria-label="Universe">
          {UNIVERSES.map((u) => (
            <button key={u} aria-pressed={f.universe === u} onClick={() => setF({ ...f, universe: u })} title={u === "other" ? "Stocks in none of the Nifty 500 index lists - mostly smaller and thinner" : undefined}>
              {UNIVERSE_LABEL[u]}
              {counts && ` (${counts[u]})`}
            </button>
          ))}
        </div>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, whiteSpace: "nowrap" }}>
          <input type="checkbox" checked={f.liquid} onChange={(e) => setF({ ...f, liquid: e.target.checked })} />
          <span className="dim">Liquid only (₹5 Cr or more traded a day)</span>
        </label>
      </div>
      {f.liquid && !liquidityKnown && data.data && (
        <p className="faint" style={{ margin: 0, fontSize: 12 }} data-testid="liquidity-pending">
          Traded value is filled in by tonight's end-of-day run, so this filter does nothing until then.
        </p>
      )}
      <div className="filters">
        <SearchBox value={f.search} onChange={(search) => setF({ ...f, search })} />
        <Select<ScreenerSort>
          label="Sort by"
          value={f.sort}
          onChange={(sort) => setF({ ...f, sort })}
          options={[
            { value: "d5", label: "5-day change" },
            { value: "d20", label: "20-day change" },
            { value: "adx", label: "Trend strength (ADX)" },
            { value: "mom", label: "12-1 month return" },
            { value: "ret3m", label: "3-month return" },
            { value: "rs", label: "Relative strength rank" },
            { value: "turnover", label: "Traded value" },
            { value: "ema20", label: "Furthest below 20-day EMA" },
            { value: "rsi3", label: "Lowest 3-day RSI" },
            { value: "symbol", label: "Symbol A to Z" },
          ]}
        />
      </div>
      <FilterBar
        active={[
          ...chipFor("Trend", f.regime, "all", regimeOptions, () => setF({ ...f, regime: "all" })),
          ...chipFor("Relative strength", f.rs, "any", rsOptions, () => setRs("any")),
          ...chipFor("52-week range", f.proximity, "all", proximityOptions, () => setF({ ...f, proximity: "all" })),
          ...chipFor("My trades", tradeFilter, "any", TRADE_FILTER_OPTIONS, () => setTradeFilter("any")),
        ]}
        onClearAll={() => {
          setF({ ...f, regime: "all", rs: "any", proximity: "all", sort: f.sort === "rs" ? "d5" : f.sort });
          setTradeFilter("any");
        }}
      >
        <Select label="Trend" value={f.regime} onChange={(regime) => setF({ ...f, regime })} options={regimeOptions} />
        <Select<RsCut>
          label="Relative strength (12-1 month)"
          value={f.rs}
          onChange={setRs}
          options={rsOptions}
        />
        <Select label="52-week range" value={f.proximity} onChange={(proximity) => setF({ ...f, proximity })} options={proximityOptions} />
        <Select<TradeFilter> label="My trades" value={tradeFilter} onChange={setTradeFilter} options={TRADE_FILTER_OPTIONS} />
      </FilterBar>
      <PresetBar storageKey="scan.presets.screener" defaults={SCREENER_DEFAULTS} filters={f} trade={tradeFilter} onApply={(filters, trade) => { setF(filters); setTradeFilter(trade); }} />
      {data.loading && <Skeleton lines={6} />}
      {data.error && <ErrorNotice error={data.error} onRetry={data.reload} />}
      {data.data && (
        <>
          <p className="dim" style={{ margin: 0 }}>
            End-of-day read for {formatDay(data.data.snapshot_date)}. {rows.length} of {data.data.rows.length} stocks. Trend comes from ADX and DMI, the 52-week range from daily bars.
          </p>
          <details className="legend">
            <summary>About these numbers</summary>
            <div>
              <strong>Universe and liquidity</strong>: the index lists are the exchange's own. Traded value is the 20-day average of price times volume; the cut-off keeps out stocks a trader could struggle to leave. Roughly half of all listed stocks fall under it.
            </div>
            <div>
              <strong>Relative strength</strong>: where the 12-1 month return ranks among the liquid stocks (100 is the best). That score is the close a month ago against the close a year ago, so the latest month is left out on purpose.
            </div>
            <div>
              <strong>Not a signal.</strong> These are filters for your own judgment. Back-tests in October 2026 of few-day setups built from these same fields (pullbacks, breakouts, squeezes, oversold bounces, demand zones) found no reliable edge after costs on liquid Nifty 500 stocks. Buying the strongest 12-1 month names for two to four weeks showed a small advantage over the whole group, but not a proven one.
            </div>
          </details>
          {data.data.rows.length === 0 ? (
            <Empty title="No snapshot yet">The end-of-day screener has not run yet. Check back after the market closes.</Empty>
          ) : rows.length === 0 ? (
            <Empty title="No stocks match">Try clearing a filter.</Empty>
          ) : (
            <>
              <div className="chips">
                <button onClick={() => downloadCsv(`screener-${data.data!.snapshot_date}.csv`, screenerCsv(rows, data.data!.snapshot_date ?? ""))}>Export CSV ({rows.length})</button>
              </div>
              <div className="stack" data-testid="screener-list">
                {visible(rows, shown).map((r) => (
                  <ScreenerCard
                    key={r.symbol}
                    row={r}
                    trade={statusOf(trades.map, r.symbol)}
                    expanded={expanded === r.symbol}
                    onToggle={() => setExpanded((cur) => (cur === r.symbol ? null : r.symbol))}
                  />
                ))}
              </div>
              {shown < rows.length && (
                <button className="btn" onClick={more}>
                  Show more ({rows.length - shown} left)
                </button>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

/** The descriptive extras on a Screener card, leaving out whatever the stock has too few bars for. */
function SwingLine({ r }: { r: ScreenerRow }) {
  const size = sizeLabel(r);
  const bits: { key: string; text: string; title: string }[] = [];
  if (r.avg_turnover_cr != null) bits.push({ key: "t", text: `₹${r.avg_turnover_cr >= 100 ? r.avg_turnover_cr.toFixed(0) : r.avg_turnover_cr.toFixed(1)} Cr/day`, title: "Average traded value over 20 days" });
  if (r.rs_12m_pctile != null) bits.push({ key: "rs", text: `RS ${r.rs_12m_pctile.toFixed(0)}`, title: "Rank of the 12-1 month return among liquid stocks (100 is the best)" });
  if (r.ret_3m_pct != null) bits.push({ key: "3m", text: `3m ${formatPct(r.ret_3m_pct, 0, true)}`, title: "Return over the last 63 trading days" });
  if (r.mom_12_1_pct != null) bits.push({ key: "12", text: `12-1m ${formatPct(r.mom_12_1_pct, 0, true)}`, title: "The close a month ago against the close a year ago" });
  if (r.dist_ema20_pct != null) bits.push({ key: "e", text: `${formatPct(r.dist_ema20_pct, 1, true)} vs 20-day EMA`, title: "How far the close is from its 20-day exponential average" });
  if (r.rsi3 != null) bits.push({ key: "r", text: `RSI(3) ${r.rsi3.toFixed(0)}`, title: "A very short-term momentum read: low is oversold, high is overbought" });
  if (r.atr_pct != null) bits.push({ key: "a", text: `moves ~${r.atr_pct.toFixed(1)}%/day`, title: "Average true range over 14 days, as a percentage of the close" });
  if (!size && bits.length === 0) return null;
  return (
    <div className="row" data-testid="swing-line">
      <span className="faint" style={{ fontSize: 12 }}>
        {size && <span className="pill pill-small" data-testid="size-badge" style={{ marginRight: 6 }}>{size}</span>}
        {bits.map((b, i) => (
          <span key={b.key} title={b.title}>
            {i > 0 && " · "}
            {b.text}
          </span>
        ))}
      </span>
    </div>
  );
}

function ScreenerCard({
  row: r,
  trade,
  expanded,
  onToggle,
}: {
  row: ScreenerRow;
  trade: TradeStatus;
  expanded: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="card scan-card" data-testid="screener-card">
      <div className="row">
        <strong>
          {r.symbol}
          <StockActions symbol={r.symbol} />
          <TradePills s={trade} />
        </strong>
        <span className="num">{formatPrice(r.close)}</span>
      </div>
      <div className="pair">
        <div>
          <div className="dim">5 days</div>
          <Signed value={r.pct_change_5d} text={formatPct(r.pct_change_5d, 1, true)} />
        </div>
        <div>
          <div className="dim">20 days</div>
          <Signed value={r.pct_change_20d} text={formatPct(r.pct_change_20d, 1, true)} />
        </div>
        <Sparkline values={r.history.map((h) => h.close)} />
      </div>
      <SwingLine r={r} />
      <div className="row">
        <span>
          {r.regime && <span className="pill">{REGIME_LABEL[r.regime]}</span>}
          {r.adx != null && <span className="faint"> ADX {r.adx.toFixed(0)}</span>}
          {r.proximity && (
            <span className={`pill ${r.proximity === "near_52w_high" ? "up" : "dn"}`} style={{ marginLeft: 6 }}>
              {PROXIMITY_LABEL[r.proximity]}
            </span>
          )}
        </span>
        <span className="field-actions">
          <ScanIconButton kind="chart" open={expanded} onClick={onToggle} />
          <ScanTradeLink symbol={r.symbol} />
        </span>
      </div>
      {expanded && (
        <>
          <ScanChartPanel exchange={r.exchange} symbol={r.symbol} />
          <AnalysisPanel symbol={r.symbol} />
        </>
      )}
    </div>
  );
}

const FNO_OPTIONS = [{ value: "any" as const, label: "Any" }, { value: "yes" as const, label: "F&O only" }, { value: "no" as const, label: "Non-F&O only" }];
const INDEX_SELECT_OPTIONS = [{ value: "", label: "Any" }, ...INDEX_OPTIONS.map((i) => ({ value: i, label: i }))];

/** A saved, per-user, typed expression evaluated against the same EOD universe the other two
 * tabs read - "weekly_close < min(weekly_low, 20) and ema(5) crosses_below ema(20)", labelled
 * "Bearish breakout", filterable to F&O stocks / an index. A price range is just another
 * condition ("close > 100 and close < 500") - no separate min/max fields, see customScreenModel.
 * See app/domain/screener_expr.py (market-data) for the expression grammar. */
function CustomScreenScan() {
  const saved = useResource(listCustomScreens, []);
  const [tab, setTab] = useState<"new" | "saved">("new");
  const [form, setForm] = useState<CustomScreenForm>(EMPTY_FORM);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [result, setResult] = useState<CustomScreenRunResult | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Same one-at-a-time inline chart as OI buildup/Screener.
  const [expanded, setExpanded] = useState<string | null>(null);
  const trades = useTradeStatus();
  const [tradeFilter, setTradeFilter] = useState<TradeFilter>("any");

  const errors = validateForm(form);

  async function preview() {
    setRunError(null);
    setResult(null);
    setExpanded(null);
    setBusy(true);
    try {
      setResult(await previewCustomScreen(formToDef(form)));
    } catch (e) {
      setRunError(e instanceof ApiError ? e.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function runSaved(s: CustomScreen) {
    setRunError(null);
    setResult(null);
    setExpanded(null);
    setBusy(true);
    try {
      setResult(await runCustomScreen(s.id));
    } catch (e) {
      setRunError(e instanceof ApiError ? e.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    setSaveError(null);
    setBusy(true);
    try {
      const def = formToDef(form);
      if (editingId) await updateCustomScreen(editingId, def);
      else await createCustomScreen(def);
      cancelEdit();
      saved.reload();
      setTab("saved");
    } catch (e) {
      setSaveError(e instanceof ApiError ? e.message : "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    await deleteCustomScreen(id).catch(() => undefined);
    if (editingId === id) cancelEdit();
    setDeletingId(null);
    saved.reload();
  }

  function edit(s: CustomScreen) {
    setEditingId(s.id);
    setForm(defToForm(s));
    setResult(null);
    setRunError(null);
    setSaveError(null);
    setTab("new"); // the form lives there, whether starting fresh or editing
  }

  function cancelEdit() {
    setEditingId(null);
    setForm(EMPTY_FORM);
  }

  return (
    <div className="stack">
      <div className="chips" role="tablist" aria-label="Custom screens">
        <button role="tab" aria-selected={tab === "new"} onClick={() => setTab("new")}>
          {editingId ? "Edit screen" : "New screen"}
        </button>
        <button role="tab" aria-selected={tab === "saved"} onClick={() => setTab("saved")}>
          Saved screens{saved.data && saved.data.length > 0 ? ` (${saved.data.length})` : ""}
        </button>
      </div>

      {tab === "new" && (
      <div className="card">
        <h2 className="section-title" style={{ marginTop: 0 }}>
          {editingId ? "Edit screen" : "New screen"}
        </h2>
        <TextField id="cs-label" label="Label" value={form.label} onChange={(label) => setForm({ ...form, label })} placeholder="e.g. Bearish breakout" inputMode="text" />
        <TextField
          id="cs-expr"
          label="Condition"
          value={form.expression}
          onChange={(expression) => setForm({ ...form, expression })}
          placeholder="weekly_close < min(weekly_low, 20) and ema(5) crosses_below ema(20)"
          inputMode="text"
          hint="Names: close, open, high, low (daily); weekly_close ...; m5_ m15_ m30_ h1_ for intraday (m15_close, m15_ema(20)). prev(x) is one bar back, prev(x, N) is N bars back. ema(N); min(x, N), max(x, N); < <= > >= == !=, crosses_above, crosses_below; and, or, not. Put daily conditions first: intraday data is fetched live, for up to 120 stocks (about a minute)."
        />
        <div className="chips" role="group" aria-label="Example conditions" style={{ marginBottom: 8 }}>
          {EXAMPLE_CONDITIONS.map((ex) => (
            <button key={ex.label} title={ex.expression} onClick={() => setForm({ ...form, expression: ex.expression })}>
              {ex.label}
            </button>
          ))}
        </div>
        <div className="filters">
          <Select<CustomScreenForm["fno"]> label="F&O" value={form.fno} onChange={(fno) => setForm({ ...form, fno })} options={FNO_OPTIONS} />
          <Select label="Index" value={form.index} onChange={(index) => setForm({ ...form, index })} options={INDEX_SELECT_OPTIONS} />
        </div>
        {errors.length > 0 && (
          <ul className="hints" aria-live="polite">
            {errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        )}
        {runError && (
          <div className="notice error" role="alert">
            {runError}
          </div>
        )}
        {saveError && (
          <div className="notice error" role="alert">
            {saveError}
          </div>
        )}
        {busy && usesIntraday(form.expression) && (
          <p className="faint" role="status" data-testid="intraday-wait" style={{ margin: "6px 0 0", fontSize: 12 }}>
            Reading intraday bars live for each stock. This can take up to a minute.
          </p>
        )}
        <div className="row" style={{ justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
          {editingId && (
            <button className="btn btn-small" onClick={cancelEdit} disabled={busy}>
              Cancel
            </button>
          )}
          <button className="btn btn-small" onClick={() => void preview()} disabled={busy || errors.length > 0}>
            Preview
          </button>
          <button className="btn btn-small btn-primary" onClick={() => void save()} disabled={busy || errors.length > 0}>
            {editingId ? "Save changes" : "Save screen"}
          </button>
        </div>
      </div>
      )}

      {result && (
        <div className="card" data-testid="custom-screen-result">
          <p className="dim" style={{ margin: 0 }}>
            {result.snapshot_date ? `EOD read for ${formatDay(result.snapshot_date)}` : "No EOD data yet - the screener has not run once."}
            {result.snapshot_date && ` · ${result.matches.length} of ${result.candidates} stocks matched`}
            {filterSummary(form) && ` (${filterSummary(form)})`}
            {usesIntraday(form.expression) && " · intraday bars read live"}
          </p>
          {result.intraday_note && (
            <p className="notice" role="note" data-testid="intraday-note" style={{ margin: "6px 0 0" }}>
              {result.intraday_note}
            </p>
          )}
          <div className="filters" style={{ marginTop: 8 }}>
            <Select<TradeFilter> label="My trades" value={tradeFilter} onChange={setTradeFilter} options={TRADE_FILTER_OPTIONS} />
          </div>
          {result.matches.length > 0 && (
            <div className="chips" style={{ marginBottom: 8 }}>
              <button onClick={() => downloadCsv(`screen-${result.snapshot_date ?? "latest"}.csv`, matchesCsv(result.matches.filter((m) => matchesTradeFilter(statusOf(trades.map, m.symbol), tradeFilter)), result.snapshot_date))}>
                Export CSV
              </button>
            </div>
          )}
          {result.snapshot_date && result.matches.length === 0 ? (
            <Empty title="No matches">Try a different condition, or loosen the filters.</Empty>
          ) : (
            <div className="stack" data-testid="custom-screen-matches">
              {result.matches.filter((m) => matchesTradeFilter(statusOf(trades.map, m.symbol), tradeFilter)).map((m) => {
                const isExpanded = expanded === m.symbol;
                return (
                  <div className="card scan-card" key={m.symbol}>
                    <div className="row">
                      <strong>
                        {m.symbol}
                        <StockActions symbol={m.symbol} />
                        <TradePills s={statusOf(trades.map, m.symbol)} />
                      </strong>
                      <span className="num">{formatPrice(m.close)}</span>
                      <span className="field-actions">
                        <ScanIconButton kind="chart" open={isExpanded} onClick={() => setExpanded((cur) => (cur === m.symbol ? null : m.symbol))} />
                        <ScanTradeLink symbol={m.symbol} />
                      </span>
                    </div>
                    {isExpanded && (
                      <>
                        <ScanChartPanel exchange={m.exchange} symbol={m.symbol} />
                        <AnalysisPanel symbol={m.symbol} />
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {tab === "saved" && (
      <>
      {saved.loading && <Skeleton lines={3} />}
      {saved.error && <ErrorNotice error={saved.error} onRetry={saved.reload} />}
      {saved.data &&
        (sortScreens(saved.data).length === 0 ? (
          <Empty title="No saved screens yet">Build one and save it.</Empty>
        ) : (
          <div className="stack" data-testid="saved-screens">
            {sortScreens(saved.data).map((s) => (
              <div className="card scan-card" key={s.id} data-testid="saved-screen">
                <div className="row">
                  <strong>{s.label}</strong>
                  {filterSummary(defToForm(s)) && <span className="faint" style={{ fontSize: 12 }}>{filterSummary(defToForm(s))}</span>}
                </div>
                <p className="faint num" style={{ margin: "4px 0", fontSize: 13 }}>
                  {s.expression}
                </p>
                <div className="row" style={{ justifyContent: "flex-end", gap: 8 }}>
                  {deletingId === s.id ? (
                    <>
                      <span className="dim" style={{ fontSize: 13 }}>Delete this screen?</span>
                      <button className="btn btn-small" onClick={() => setDeletingId(null)} disabled={busy}>
                        Keep
                      </button>
                      <button className="btn btn-small btn-danger" onClick={() => void remove(s.id)} disabled={busy}>
                        Confirm delete
                      </button>
                    </>
                  ) : (
                    <>
                      <button className="btn btn-small" onClick={() => edit(s)}>
                        Edit
                      </button>
                      <button className="btn btn-small" onClick={() => void runSaved(s)} disabled={busy}>
                        Run
                      </button>
                      <button className="btn btn-small btn-danger" onClick={() => setDeletingId(s.id)}>
                        Delete
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        ))}
      </>
      )}
    </div>
  );
}
