import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { createPriceAlert, type AlertDirection } from "../api/priceAlerts";
import { describeAlert, parsePrice } from "../pages/alertsModel";
import { formatPrice } from "../format";

type Props = {
  exchange: string;
  symbol: string;
  /** The live price, or null when there is none: it decides which way the level has to be crossed. */
  price: number | null;
  value: string;
  onValue: (value: string) => void;
  /** Set while the next click on the chart fills in the level. */
  picking: boolean;
  onPicking: (on: boolean) => void;
  onClose: () => void;
};

/** Which way the price has to move to reach the level. With no price to compare, either way counts. */
export function directionTo(level: number, price: number | null): AlertDirection {
  if (price == null || level === price) return "cross";
  return level > price ? "above" : "below";
}

/** A one-off price alert set from a chart: the server watches it and sends it to Telegram, with this page closed. */
export function PriceAlertBar({ exchange, symbol, price, value, onValue, picking, onPicking, onClose }: Props) {
  const [busy, setBusy] = useState(false);
  // What happened to one particular level: a different level (typed or picked) starts clean.
  const [result, setResult] = useState<{ level: string; done?: string; error?: string } | null>(null);
  const done = result?.level === value ? result.done : undefined;
  const error = result?.level === value ? result.error : undefined;
  const level = parsePrice(value);
  const valid = !Number.isNaN(level);
  const direction = valid ? directionTo(level, price) : "cross";

  async function add(e: FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setBusy(true);
    setResult(null);
    try {
      const made = await createPriceAlert({ exchange, symbol, target_price: level, direction, repeat: false });
      setResult({ level: value, done: `Alert added: ${describeAlert(made)}.` });
    } catch (err) {
      setResult({ level: value, error: err instanceof Error ? err.message : "Could not add the alert. Try again." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="ws-alerts" aria-label={`Price alert on ${symbol}`} onSubmit={add}>
      <label>
        Alert me when {symbol} reaches{" "}
        <input className="num" style={{ width: 110 }} inputMode="decimal" aria-label="Alert price" value={value} autoFocus onChange={(e) => onValue(e.target.value)} />
      </label>
      <button type="button" className="chip-btn" aria-pressed={picking} onClick={() => onPicking(!picking)}>
        {picking ? "Click the chart…" : "Pick on chart"}
      </button>
      <button type="submit" className="btn btn-small" disabled={!valid || busy || done != null}>
        {busy ? "Adding…" : "Add alert"}
      </button>
      <button type="button" className="link-btn" onClick={onClose}>
        Close
      </button>
      {valid && price != null && !done && (
        <span className="faint">
          {symbol} is {formatPrice(price)} now: you are told once, when it {direction === "above" ? "rises" : direction === "below" ? "falls" : "crosses"} to {formatPrice(level)}.
        </span>
      )}
      {done && (
        <span role="status">
          {done} <Link to="/more/alerts">All alerts</Link>
        </span>
      )}
      {error && (
        <span role="alert">
          {error} <Link to="/more/alerts">Open Alerts</Link>
        </span>
      )}
    </form>
  );
}
