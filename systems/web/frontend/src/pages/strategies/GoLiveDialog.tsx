import { useState } from "react";
import { api, ApiError } from "../../api/http";
import type { Strategy } from "../../api/strategies";
import { useIsAdmin } from "../../auth/AuthContext";
import { decodeClaims, getToken } from "../../auth/token";
import { Sheet } from "../../components/Sheet";
import { useResource } from "../../hooks/useResource";
import { isInHouse } from "../../strategies/model";

type StrategyAccount = { live_trading_user_id: string | null; live_trading_enabled: boolean; kill_switch: boolean };

/** null when the strategy has no account of its own (or none this user may see), which execution answers with a 404. */
const getStrategyAccount = (id: string) =>
  api<StrategyAccount>("execution", `/accounts/strategy/${id}`).catch((e) => {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  });

/** Mirrors execution's own rule for an automated order (position_manager.open_position): real only with a dedicated account
 * that has live trading on, for NSE/MCX shares or futures. Options and CRYPTO are always paper. */
function canBeReal(s: Strategy): boolean {
  return (s.segment === "NSE" || s.segment === "MCX") && (s.instrument_type === "spot" || s.instrument_type === "future");
}

export function GoLiveDialog({ s, busy, onCancel, onConfirm }: { s: Strategy; busy: boolean; onCancel: () => void; onConfirm: (resetEngineRun: boolean) => void }) {
  const [reEnter, setReEnter] = useState(false);
  const isAdmin = useIsAdmin();
  const account = useResource(() => getStrategyAccount(s.id), [s.id], { enabled: canBeReal(s) });
  // Someone else's account also answers 404, so "no account" only proves paper for your own strategy or an admin.
  const seesItsAccount = isAdmin || (s.created_by != null && s.created_by === decodeClaims(getToken() ?? "")?.sub);

  const checking = canBeReal(s) && account.loading;
  const liveOn = canBeReal(s) && Boolean(account.data?.live_trading_user_id && account.data.live_trading_enabled);
  const heldBack = liveOn && Boolean(account.data?.kill_switch);
  const real = liveOn && !heldBack;
  const unknown = canBeReal(s) && !checking && !account.data && (Boolean(account.error) || !seesItsAccount);
  const entersNow = isInHouse(s) && s.seed_on_activation && (reEnter || !s.last_signal_at);

  return (
    <Sheet label={`Go live with ${s.name}?`} onClose={onCancel}>
      <div className="stack">
        <strong>Go live with {s.name}?</strong>
        {checking ? (
          <p className="faint">Checking whether this trades real money…</p>
        ) : real ? (
          <div className="notice error">
            <strong>Real money.</strong> Its signals will place orders with your broker.
          </div>
        ) : heldBack ? (
          <div className="notice">
            <strong>Paper for now.</strong> This strategy has live trading on, but the platform kill switch is on. Once the switch is turned off, its
            signals will place real orders.
          </div>
        ) : unknown ? (
          <div className="notice error">Couldn't check whether this trades real money.</div>
        ) : (
          <div className="notice">
            <strong>Paper trading.</strong> Its signals open practice positions; no order goes to your broker.
          </div>
        )}
        <p style={{ margin: 0 }}>{isInHouse(s) ? "The engine will start watching its rule and trade when it fires." : `It will start acting on signals from ${s.source_type}.`}</p>
        {entersNow && <p style={{ margin: 0 }}>It will enter on the current trend at the next check, without waiting for a new signal.</p>}
        {isInHouse(s) && (
          <label className="check">
            <input type="checkbox" checked={reEnter} onChange={(e) => setReEnter(e.target.checked)} />
            <span>
              Re-enter now
              <span className="faint" style={{ display: "block", fontSize: 12 }}>
                {s.seed_on_activation
                  ? "Forgets the last signal it acted on, so it takes the current trend again."
                  : "Forgets the last signal it acted on, so a recent one may be traded again. It does not enter without a signal."}
              </span>
            </span>
          </label>
        )}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button className="btn btn-small" onClick={onCancel}>
            Cancel
          </button>
          <button className={`btn btn-small ${real ? "btn-danger" : "btn-primary"}`} disabled={busy || checking} onClick={() => onConfirm(reEnter)}>
            {real ? "Go live with real money" : "Start"}
          </button>
        </div>
      </div>
    </Sheet>
  );
}
