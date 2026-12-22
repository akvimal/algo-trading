import { Popover } from "../chart/Popover";
import { ComboIcon } from "../chart/icons";
import { comboLabel, hasCombo, sameSide, type Combo, isActiveCombo } from "./combos";
import { paneCount, type WorkstationState } from "./state";

type Props = {
  ws: WorkstationState;
  combos: Combo[];
  onApply: (combo: Combo) => void;
  onRemove: (id: string) => void;
  onSave: () => void;
};

/** Saved instrument pairs for the two-chart layouts - replaces the old single hardcoded
 * "NIFTY + BANKNIFTY" button. Applying one switches to a two-chart layout (or keeps the current
 * one, if already two-up); saving offers the two charts on screen right now, once the two sides
 * genuinely differ (a different instrument, OR the same one at two different intervals - a
 * multi-timeframe combo) and that exact pair is not already saved. */
/** A small market flag for a symbol: which market it trades on (NSE / MCX / crypto). */
const MARKET_FLAG: Record<string, { text: string; color: string }> = {
  NSE: { text: "NSE", color: "#3ddc97" },
  MCX: { text: "MCX", color: "#f5b74a" },
  CRYPTO: { text: "CRY", color: "#4cc2ff" },
};
function Flag({ segment }: { segment: string }) {
  const f = MARKET_FLAG[segment] ?? { text: segment, color: "#93a1b1" };
  return (
    <span aria-hidden="true" title={segment} style={{ fontSize: 9, fontWeight: 700, padding: "0 4px", borderRadius: 3, border: `1px solid ${f.color}`, color: f.color, marginRight: 3 }}>
      {f.text}
    </span>
  );
}

export function CombosMenu({ ws, combos, onApply, onRemove, onSave }: Props) {
  const canSave = paneCount(ws) === 2 && !sameSide(ws.panes[0], ws.panes[1]) && !hasCombo(combos, ws.panes[0], ws.panes[1]);
  // The button says which saved pair is on screen right now (and how many are saved); with none of them on screen it
  // just says Combos. The accessible name keeps "Combos" so it is still recognisable as this menu.
  const active = combos.find((c) => isActiveCombo(ws, c));
  const buttonLabel = `Combos${active ? `: ${active.label}` : ""}${combos.length ? `, ${combos.length} saved` : ""}`;
  return (
    <Popover label="Combos" icon={<ComboIcon />} text={active?.label} buttonLabel={buttonLabel} badge={combos.length || undefined}>
      {(close) => (
        <>
      {combos.length === 0 && (
        <p className="faint" style={{ margin: "0 0 8px" }}>
          No saved combos yet.
        </p>
      )}
      {combos.map((c) => (
        <div className="menu-row" key={c.id}>
          <button type="button" className="link-btn" aria-pressed={isActiveCombo(ws, c)} title={`Show ${c.label} together, linked`} onClick={() => { onApply(c); close(); }}>
            <Flag segment={c.a.segment} />
            {c.a.segment !== c.b.segment && <Flag segment={c.b.segment} />}
            {c.label}
          </button>
          <button type="button" className="icon-btn" aria-label={`Remove ${c.label}`} onClick={() => onRemove(c.id)}>
            ✕
          </button>
        </div>
      ))}
      {canSave && (
        <button type="button" className="link-btn" style={{ marginTop: 8 }} onClick={() => { onSave(); close(); }}>
          + Save {comboLabel(ws.panes[0], ws.panes[1])}
        </button>
      )}
        </>
      )}
    </Popover>
  );
}
