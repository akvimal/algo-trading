import { useEffect, useState } from "react";
import { getComboMargin, getLotSizeForSecurity, getOptionLegPreview, getOrderCharges } from "../api/trade";
import type { OptionLegPreviewLeg } from "../api/types";
import { formatInr } from "../format";

type Props = {
  segment: "NSE" | "MCX";
  symbol: string;
  side: "BUY" | "SELL";
  style: "naked" | "spread" | "credit_spread";
  moneyness: string;
  spreadWidth: number;
  expiry: string | null;
  primaryStrike: number | null;
  secondStrike: number | null;
  /** Null when the server decides the size: figures are then for one lot. */
  lots: number | null;
  price: number | null;
  holdOvernight: boolean;
};

type Costs = {
  legs: (OptionLegPreviewLeg & { premium: number })[];
  units: number;
  net: number; // paid (positive) or received (negative), per unit
  maxLoss: number;
  maxProfit: number | null; // null = a single bought option: the strikes set no ceiling
  charges: number | null;
  margin: number | null;
  marginProblem: string | null;
};

const SETTLE_MS = 600;
const message = (e: unknown) => (e instanceof Error ? e.message : "try again later");

async function load(p: Props): Promise<Costs> {
  const single = p.style === "naked";
  const preview = await getOptionLegPreview(p.segment, p.symbol, p.side, p.style, p.moneyness, single ? undefined : p.spreadWidth, {
    expiry: p.expiry,
    primaryStrike: p.primaryStrike,
    secondStrike: single ? null : p.secondStrike,
  });
  if (preview.legs.some((l) => l.premium == null || !l.security_id)) throw new Error("no premium is available for these strikes right now");
  const legs = preview.legs as Costs["legs"];
  const lotSize = await getLotSizeForSecurity(legs[0].security_id as string, p.segment);
  const units = (p.lots ?? 1) * lotSize;
  const net = legs.reduce((sum, l) => sum + (l.action === "BUY" ? l.premium : -l.premium), 0);
  // A single option is only ever bought; with two legs the strike width caps both the loss and the gain.
  const width = legs.length > 1 ? Math.abs(legs[0].strike - legs[1].strike) : null;
  const maxLoss = (width == null ? net : net >= 0 ? net : width + net) * units;
  const maxProfit = width == null ? null : (net >= 0 ? width - net : -net) * units;

  const [charged, margined] = await Promise.allSettled([
    Promise.all(
      legs.map((l) =>
        getOrderCharges({ segment: p.segment, instrument_type: "option", horizon: p.holdOvernight ? "positional" : "intraday", side: l.action, price: l.premium, quantity: units }),
      ),
    ),
    // A bought option blocks only its premium. Two legs need Dhan's calculator, except on MCX, whose quantity units are unconfirmed.
    width != null && p.segment === "NSE"
      ? getComboMargin(p.segment, legs.map((l) => ({ security_id: l.security_id as string, action: l.action, price: l.premium, quantity: units })), p.holdOvernight)
      : Promise.resolve(null),
  ]);
  const total = margined.status === "fulfilled" ? margined.value?.raw?.totalMargin : undefined;
  return {
    legs,
    units,
    net,
    maxLoss,
    maxProfit,
    charges: charged.status === "fulfilled" ? charged.value.reduce((sum, c) => sum + c.total, 0) : null,
    margin: typeof total === "number" ? total : null,
    marginProblem: margined.status === "rejected" ? message(margined.reason) : null,
  };
}

/** What an option order would cost before it is placed: the legs the server would pick, the premium, the most it can lose or make, the
 * charges and, for a spread, Dhan's margin. */
export function OptionCosts(props: Props) {
  const { segment, symbol, side, style, moneyness, spreadWidth, expiry, primaryStrike, secondStrike, lots, price, holdOvernight } = props;
  const [costs, setCosts] = useState<Costs | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // Not every price tick: strikes and premiums are asked for again when the order changes or the underlying moves about 0.5%.
  const priceStep = price != null && price > 0 ? Math.round(Math.log(price) * 200) : null;

  useEffect(() => {
    let cancelled = false;
    setCosts(null);
    setProblem(null);
    const timer = window.setTimeout(() => {
      load(props).then(
        (c) => !cancelled && setCosts(c),
        (e) => !cancelled && setProblem(message(e)),
      );
    }, SETTLE_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- priceStep stands in for price
  }, [segment, symbol, side, style, moneyness, spreadWidth, expiry, primaryStrike, secondStrike, lots, priceStep, holdOvernight]);

  const box = { className: "faint", style: { fontSize: 12, marginTop: 4 }, "data-testid": "option-costs" };
  if (problem) return <div {...box}>Cost not available: {problem}</div>;
  if (!costs) return <div {...box}>Working out the cost…</div>;
  return (
    <div {...box}>
      <span style={{ display: "block" }}>
        {costs.legs.map((l) => `${l.action === "BUY" ? "Buy" : "Sell"} ${l.strike} ${l.option_type} at ${l.premium.toFixed(2)}`).join(" · ")} · expiry {costs.legs[0].expiry}
      </span>
      {lots == null ? "For 1 lot (the server decides how many): quantity " : "Quantity "}
      <span className="num">{costs.units}</span> · {costs.net >= 0 ? "Premium paid" : "Premium received"} <span className="num">{formatInr(Math.abs(costs.net) * costs.units)}</span>
      {" · "}Max loss <span className="num">{formatInr(costs.maxLoss)}</span>
      {costs.maxProfit != null && <> · Max profit <span className="num">{formatInr(costs.maxProfit)}</span></>}
      {costs.margin != null && <> · Margin (Dhan) <span className="num">{formatInr(costs.margin)}</span></>}
      {costs.charges != null && <> · Charges about <span className="num">{formatInr(costs.charges)}</span> in and out</>}
      {costs.marginProblem && <span style={{ display: "block" }}>Margin not available: {costs.marginProblem}</span>}
    </div>
  );
}
