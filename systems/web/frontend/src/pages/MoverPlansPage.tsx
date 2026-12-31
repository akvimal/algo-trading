import { useState } from "react";
import { api } from "../api/http";
import { Empty, ErrorNotice, Skeleton } from "../components/bits";
import { formatDay, istDayKey } from "../format";
import { useResource } from "../hooks/useResource";

type Item = { key: string; value: number | null; points: number | null; weight: number; rule: string };
type Part = { points: number; weight: number; available: number; items?: Item[] };
type Inputs = {
  currency?: string | null; industry?: string | null; sector?: string | null;
  statements?: { years: string[] } & Record<string, (number | null)[] | string[]>;
  dhan?: { CO?: Record<string, number | string | null>; RATIOS?: Record<string, number | null>; SHP?: Record<string, number | null> };
};
type Score = { scored_on: string; scale_version: string; total: number | null; coverage: number; parts: Record<string, Part>; inputs: Inputs; reason: string | null };
type Plan = {
  id: number; symbol: string; analysed_on: string; day_change_pct: number; close: number;
  entry_lo: number | null; entry_hi: number | null; entry: number | null; stop: number | null; target1: number | null; target2: number | null; reward_risk: number | null;
  status: string; status_reason: string | null; expires_on: string; quantity: number | null; entry_price: number | null; half_exit_price: number | null; exit_price: number | null; pnl: number | null;
  fundamentals: Score | null; events: { at: string; event: string; detail: string }[];
};

type Show = "live" | "closed" | "all";
const SHOW: { id: Show; label: string }[] = [{ id: "live", label: "Watching" }, { id: "closed", label: "Closed trades" }, { id: "all", label: "All analysed" }];
const STATUS: Record<string, string> = {
  waiting: "Waiting for entry", open: "Bought", trailing: "Half sold, trailing", closed: "Closed", not_armed: "Not armed", cancelled: "Cancelled", expired: "Expired",
};
const PART: Record<string, string> = { growth: "Growth", profitability: "Profitability", balance_sheet: "Balance sheet", cash_quality: "Cash quality", valuation: "Valuation", ownership: "Ownership" };

const FIGURE: Record<string, string> = {
  sales_growth_1y: "Sales growth, 1 year (%)", sales_growth_3y: "Sales growth, 3 years a year (%)", profit_growth_1y: "Profit growth, 1 year (%)",
  profit_growth_3y: "Profit growth, 3 years a year (%)", roce: "ROCE (%)", margin_change: "Operating margin change (points)", debt_to_equity: "Debt to equity",
  cfo_to_profit: "Operating cash / profit", pe: "P/E", promoter_change_3y: "Promoter change, 3 years (points)", pledge: "Pledged (%)",
};
const STATEMENT: [string, string][] = [
  ["sales", "Sales"], ["operating_income", "Operating profit"], ["net_profit", "Net profit"], ["debt", "Debt"], ["equity", "Equity"], ["operating_cash_flow", "Operating cash flow"],
];
const label = (key: string) => key.toLowerCase().replace(/_/g, " ").replace(/\b(pe|pb|eps|roe|roce|ebitda|dii|fii)\b/g, (m) => m.toUpperCase());

/** The figures kept with a score: yearly statements (Yahoo) and Dhan's ratios and shareholding, which are shown but not scored. */
function Figures({ inputs }: { inputs: Inputs }) {
  const s = inputs.statements;
  // Rupee filers in crore; a company reporting in another currency in millions.
  const rupees = !inputs.currency || inputs.currency === "INR";
  const unit = rupees ? "₹ Cr" : `${inputs.currency} million`;
  const scale = rupees ? 1e7 : 1e6;
  const groups = [["Overview", inputs.dhan?.CO], ["Ratios", inputs.dhan?.RATIOS], ["Shareholding (%)", inputs.dhan?.SHP]] as const;
  return (
    <>
      {s && s.years.length > 0 && (
        <div style={{ overflowX: "auto", marginTop: 8 }}>
          <table style={{ fontSize: 12, borderSpacing: "8px 2px" }}>
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>{unit}</th>
                {s.years.slice(0, 4).map((y) => <th key={y}>{y.slice(0, 7)}</th>)}
              </tr>
            </thead>
            <tbody>
              {STATEMENT.map(([key, name]) => (
                <tr key={key}>
                  <td>{name}</td>
                  {s.years.slice(0, 4).map((y, i) => {
                    const v = (s[key] as (number | null)[] | undefined)?.[i];
                    return <td key={y} style={{ textAlign: "right" }}>{v == null ? "–" : Math.round(v / scale).toLocaleString("en-IN")}</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {groups.map(([title, data]) => data && (
        <div key={title} style={{ marginTop: 8 }}>
          <div className="faint">{title}, from Dhan (not scored)</div>
          {Object.entries(data).filter(([, v]) => v != null).map(([k, v]) => (
            <div key={k}>{label(k)}: {typeof v === "number" ? num(v) : v}</div>
          ))}
        </div>
      ))}
    </>
  );
}

const num = (v: number | null) => (v == null ? "–" : v.toLocaleString("en-IN", { maximumFractionDigits: 2 }));
const scoreText = (s: Score | null) => (!s ? "not read" : s.total == null ? "not scored" : `${Math.round(s.total)}/100`);

/** Where the price is now, and for a plan still waiting, how far that is from its entry. */
function priceLine(p: Plan, price: number | undefined): string {
  if (price == null || !["waiting", "open", "trailing"].includes(p.status)) return "";
  const away = p.status === "waiting" && p.entry ? ` (${((price / p.entry - 1) * 100).toFixed(1)}% from entry)` : "";
  return ` · now ${num(price)}${away}`;
}

/** Calendar days since the plan was made, counted in India. */
function ageText(analysedOn: string): string {
  const days = Math.round((Date.parse(istDayKey(new Date())) - Date.parse(analysedOn)) / 86_400_000);
  return days <= 0 ? "made today" : `${days} day${days === 1 ? "" : "s"} old`;
}

/** Bought plans first (they are held), then waiting plans with the nearest entry on either side; one with no price goes last. */
function byCloseness(plans: Plan[], prices: Record<string, number>): Plan[] {
  const rank = (p: Plan) => {
    if (p.status !== "waiting") return -1;
    const price = prices[p.symbol];
    return price != null && p.entry ? Math.abs(price / p.entry - 1) : Number.MAX_VALUE;
  };
  return [...plans].sort((a, b) => rank(a) - rank(b));
}

/** The mover scan's price watch: each Nifty 500 stock that jumped, the business score, the price plan and the paper trade. Nothing here places an order. */
export function MoverPlansPage() {
  const [show, setShow] = useState<Show>("live");
  const [open, setOpen] = useState<number | null>(null);
  const plans = useResource(() => api<Plan[]>("marketData", `/stock-plans?show=${show}`), [show]);

  const symbols = [...new Set((plans.data ?? []).filter((p) => ["waiting", "open", "trailing"].includes(p.status)).map((p) => p.symbol))];
  const quotes = useResource(
    () => api<{ prices: Record<string, number> }>("marketData", "/quotes/ltp/batch", { method: "POST", json: { exchange: "NSE", symbols } }),
    [symbols.join(",")],
    { pollMs: 60_000, enabled: symbols.length > 0 },
  );

  const listed = show === "live" ? byCloseness(plans.data ?? [], quotes.data?.prices ?? {}) : (plans.data ?? []);

  return (
    <div className="stack">
      <h1>Mover plans</h1>
      <p className="faint" style={{ margin: 0 }}>
        Each evening, Nifty 500 stocks that closed 3% or more up get a business score and a price plan from their weekly turning points. Plans are watched on 15-minute candles. Paper only: no orders are placed.
        The score says how the business measures up, not how likely the trade is to work.
      </p>

      <div className="chips" role="group" aria-label="Show">
        {SHOW.map((s) => (
          <button key={s.id} aria-pressed={show === s.id} onClick={() => setShow(s.id)}>{s.label}</button>
        ))}
      </div>

      {show === "live" && listed.length > 1 && <p className="faint" style={{ margin: 0, fontSize: 12 }}>Bought plans first, then waiting plans nearest their entry.</p>}

      {plans.loading && <Skeleton lines={4} />}
      {plans.error && !plans.data && <ErrorNotice error={plans.error} onRetry={plans.reload} />}
      {plans.data && plans.data.length === 0 && <Empty title="Nothing here yet">The scan runs on weekdays at about 17:20 IST.</Empty>}
      {listed.map((p) => (
        <div className="card" key={p.id}>
          <button className="btn" style={{ width: "100%", textAlign: "left" }} aria-expanded={open === p.id} onClick={() => setOpen(open === p.id ? null : p.id)}>
            <strong>{p.symbol}</strong> · {STATUS[p.status] ?? p.status} · score {scoreText(p.fundamentals)}
            <div className="faint" style={{ fontSize: 12 }}>
              +{p.day_change_pct}% on {formatDay(p.analysed_on)} · entry {num(p.entry_price ?? p.entry)} · stop {num(p.stop)} · target {num(p.target1)}
              {p.pnl != null && ` · P&L ${num(p.pnl)}`}
              {p.reward_risk != null && ` · reward to risk ${num(p.reward_risk)}`}
              {["waiting", "open", "trailing"].includes(p.status) && ` · ${ageText(p.analysed_on)}`}
              {priceLine(p, quotes.data?.prices?.[p.symbol])}
            </div>
          </button>
          {open === p.id && (
            <div style={{ marginTop: 8, fontSize: 13 }}>
              <div>
                Entry zone {num(p.entry_lo)}–{num(p.entry_hi)} · next target {num(p.target2)} · close then {num(p.close)}
              </div>
              {p.status_reason && <div className="faint">{p.status_reason}</div>}
              {p.status === "waiting" && <div className="faint">Lapses on {formatDay(p.expires_on)} if not entered.</div>}
              {p.quantity != null && <div>Paper quantity {p.quantity}{p.half_exit_price != null && ` · half sold at ${num(p.half_exit_price)}`}{p.exit_price != null && ` · out at ${num(p.exit_price)}`} (before charges)</div>}
              {p.fundamentals && (
                <div style={{ marginTop: 6 }}>
                  <div className="faint">
                    Scored {formatDay(p.fundamentals.scored_on)}, scale {p.fundamentals.scale_version}, {p.fundamentals.coverage}% of figures read{p.fundamentals.reason ? `: ${p.fundamentals.reason}` : ""}
                  </div>
                  {Object.entries(p.fundamentals.parts).map(([key, part]) => (
                    <div key={key} style={{ marginTop: 4 }}>
                      <strong>{PART[key] ?? key}: {part.available ? `${part.points} of ${part.available}` : "not available"}</strong>
                      {part.items?.map((it) => (
                        <div key={it.key} style={{ paddingLeft: 10 }}>
                          {FIGURE[it.key] ?? it.key}: {num(it.value)} → {it.points == null ? "not scored" : `${it.points} of ${it.weight}`}
                          <div className="faint" style={{ fontSize: 11 }}>{it.rule}</div>
                        </div>
                      ))}
                    </div>
                  ))}
                  <Figures inputs={p.fundamentals.inputs} />
                </div>
              )}
              <div className="faint" style={{ marginTop: 6 }}>
                {p.events.map((e, i) => (
                  <div key={i}>{formatDay(e.at.slice(0, 10))}: {e.detail}</div>
                ))}
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
