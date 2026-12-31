import { useEffect, useState } from "react";
import { getOrderCharges, getOrderMargin } from "../api/trade";
import { formatInr } from "../format";

type Props = {
  segment: "NSE" | "MCX";
  instrument: "spot" | "future";
  /** What Dhan calls it: the stock, or the futures contract. Null until it has resolved. */
  symbol: string | null;
  side: "BUY" | "SELL";
  /** Shares, or lots x lot size. */
  units: number;
  price: number;
  holdOvernight: boolean;
};

type Costs = { charges: number | null; margin: number | null; marginProblem: string | null };

/** Wait for typing to settle: Dhan's margin calculator is rate-limited. */
const SETTLE_MS = 600;

/** What the order is worth, what the broker would block for it and what it would cost in charges, before it is placed. */
export function OrderCosts({ segment, instrument, symbol, side, units, price, holdOvernight }: Props) {
  const [costs, setCosts] = useState<Costs | null>(null);
  // The live price ticks all the time: a new figure is asked for when the order changes, or the price moves by about 1%.
  const priceStep = Math.round(Math.log(price) * 100);

  useEffect(() => {
    let cancelled = false;
    setCosts(null);
    const timer = window.setTimeout(async () => {
      const wantsMargin = segment === "NSE" && symbol != null;
      const [charges, margin] = await Promise.allSettled([
        getOrderCharges({ segment, instrument_type: instrument, horizon: holdOvernight ? "positional" : "intraday", side, price, quantity: units }),
        wantsMargin ? getOrderMargin({ symbol, action: side, quantity: units, price: Number(price.toFixed(2)), carry: holdOvernight }) : Promise.resolve(null),
      ]);
      if (cancelled) return;
      const total = charges.status === "fulfilled" ? charges.value?.total : undefined;
      const blocked = margin.status === "fulfilled" ? margin.value?.raw?.totalMargin : undefined;
      setCosts({
        charges: typeof total === "number" ? total : null,
        margin: typeof blocked === "number" ? blocked : null,
        marginProblem: wantsMargin && margin.status === "rejected" ? (margin.reason instanceof Error ? margin.reason.message : "try again later") : null,
      });
    }, SETTLE_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- priceStep stands in for price
  }, [segment, instrument, symbol, side, units, priceStep, holdOvernight]);

  return (
    <div className="faint" style={{ fontSize: 12, marginTop: 4 }} data-testid="order-costs">
      Quantity <span className="num">{units}</span> · Order value <span className="num">{formatInr(units * price)}</span>
      {costs?.margin != null && (
        <> · Margin (Dhan) <span className="num">{formatInr(costs.margin)}</span></>
      )}
      {costs?.charges != null && (
        <> · Charges about <span className="num">{formatInr(costs.charges)}</span> in and out</>
      )}
      {costs?.marginProblem && <span style={{ display: "block" }}>Margin not available: {costs.marginProblem}</span>}
    </div>
  );
}
