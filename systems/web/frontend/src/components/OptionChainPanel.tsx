import { useState } from "react";
import { getExpiries, getOptionChain } from "../api/trade";
import type { OptionChain } from "../api/types";
import { formatDay, formatPrice } from "../format";
import { useResource } from "../hooks/useResource";
import { ErrorNotice, Skeleton } from "./bits";

const EACH_SIDE = 8;

export type ChainPick = { optionType: "CE" | "PE"; strike: number; expiry: string };

/** The strikes around the price, in order. */
export function nearStrikes(chain: OptionChain, eachSide = EACH_SIDE) {
  const { strikes, underlying_last_price: spot } = chain;
  if (strikes.length === 0) return { rows: [], atm: null };
  const at = strikes.reduce((best, s, i) => (Math.abs(s.strike - spot) < Math.abs(strikes[best].strike - spot) ? i : best), 0);
  return { rows: strikes.slice(Math.max(0, at - eachSide), at + eachSide + 1), atm: strikes[at].strike };
}

const lakh = (v: number | undefined) => (v == null ? "–" : (v / 1e5).toFixed(1));
const oiChange = (leg: { oi: number; previous_oi?: number | null } | null | undefined) => (leg?.previous_oi == null ? undefined : leg.oi - leg.previous_oi);

/** The chain: nothing is fetched until it is opened, and then only when asked again (the data feed is rate limited). With `onPick`, a
 * call or put price is a button that hands that strike to the order ticket; nothing is placed from here. */
export function OptionChainPanel({ exchange, symbol, onPick }: { exchange: string; symbol: string; onPick?: (pick: ChainPick) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="legend" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>Option chain</summary>
      {open && <Chain exchange={exchange} symbol={symbol} onPick={onPick} />}
    </details>
  );
}

function Chain({ exchange, symbol, onPick }: { exchange: string; symbol: string; onPick?: (pick: ChainPick) => void }) {
  const [picked, setPicked] = useState<{ symbol: string; expiry: string } | null>(null);
  const expiries = useResource(() => getExpiries(exchange, symbol), [exchange, symbol]);
  const expiry = picked?.symbol === symbol ? picked.expiry : (expiries.data?.[0] ?? null);
  const chain = useResource(() => getOptionChain(exchange, symbol, expiry ?? ""), [exchange, symbol, expiry], { enabled: expiry != null });

  if (expiries.error) return <ErrorNotice error={expiries.error} onRetry={expiries.reload} />;
  if (expiries.data && expiries.data.length === 0) return <p className="dim">{symbol} has no options.</p>;
  const { rows, atm } = chain.data ? nearStrikes(chain.data) : { rows: [], atm: null };
  const price = (optionType: "CE" | "PE", strike: number, last: number | undefined) =>
    onPick && last != null && expiry ? (
      <button className="link-btn" aria-label={`Buy ${strike} ${optionType}`} title="Put this option on the order ticket" onClick={() => onPick({ optionType, strike, expiry })}>
        {formatPrice(last)}
      </button>
    ) : (
      formatPrice(last)
    );

  return (
    <div className="option-chain">
      <div className="row">
        <select aria-label="Expiry" value={expiry ?? ""} onChange={(e) => setPicked({ symbol, expiry: e.target.value })}>
          {(expiries.data ?? []).map((d) => (
            <option key={d} value={d}>
              {formatDay(d)}
            </option>
          ))}
        </select>
        <button className="btn btn-small" onClick={chain.reload}>
          Refresh
        </button>
      </div>
      {(expiries.loading || chain.loading) && <Skeleton lines={4} />}
      {chain.error && <ErrorNotice error={chain.error} onRetry={chain.reload} />}
      {chain.data && (
        <>
          <p className="faint" style={{ fontSize: 12, margin: "4px 0" }}>
            {symbol} at {formatPrice(chain.data.underlying_last_price)}. Open interest and its change are in lakh.{onPick && " Tap a call or put price to put it on the ticket."}
          </p>
          <table className="t">
            <thead>
              <tr>
                <th>Call OI</th>
                <th>Chg</th>
                <th>Call</th>
                <th>Strike</th>
                <th>Put</th>
                <th>Chg</th>
                <th>Put OI</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.strike} className={s.strike === atm ? "atm" : undefined}>
                  <td className="num">{lakh(s.ce?.oi)}</td>
                  <td className="num faint">{lakh(oiChange(s.ce))}</td>
                  <td className="num">{price("CE", s.strike, s.ce?.last_price)}</td>
                  <th scope="row" className="num">
                    {formatPrice(s.strike)}
                  </th>
                  <td className="num">{price("PE", s.strike, s.pe?.last_price)}</td>
                  <td className="num faint">{lakh(oiChange(s.pe))}</td>
                  <td className="num">{lakh(s.pe?.oi)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
