import { useState, type FormEvent } from "react";
import { loadPresets, matchingPreset, storePresets, withPreset, type Preset } from "../pages/scanExtras";
import type { TradeFilter } from "../pages/scanTradeStatus";

type Props<F> = {
  storageKey: string;
  defaults: F;
  filters: F;
  trade: TradeFilter;
  onApply: (filters: F, trade: TradeFilter) => void;
};

/** Save the filters on screen under a name, and bring them back later. */
export function PresetBar<F extends object>({ storageKey, defaults, filters, trade, onApply }: Props<F>) {
  const [presets, setPresets] = useState<Preset<F>[]>(() => loadPresets(storageKey, defaults));
  const [naming, setNaming] = useState<string | null>(null);
  const current = matchingPreset(presets, filters, trade);

  const keep = (next: Preset<F>[]) => {
    setPresets(next);
    storePresets(storageKey, next);
  };

  function save(e: FormEvent) {
    e.preventDefault();
    const name = naming?.trim();
    if (!name) return;
    keep(withPreset(presets, { name, filters, trade }));
    setNaming(null);
  }

  return (
    <div className="chips" role="group" aria-label="Saved filters" style={{ alignItems: "center" }}>
      {presets.map((p) => (
        <button key={p.name} aria-pressed={current?.name === p.name} onClick={() => onApply(p.filters, p.trade)}>
          {p.name}
        </button>
      ))}
      {naming != null ? (
        <form onSubmit={save} style={{ display: "inline-flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
          <input aria-label="Preset name" value={naming} maxLength={30} autoFocus placeholder="Name these filters" onChange={(e) => setNaming(e.target.value)} />
          <button type="submit" className="btn btn-small" disabled={!naming.trim()}>
            Save
          </button>
          <button type="button" className="link-btn" onClick={() => setNaming(null)}>
            Cancel
          </button>
        </form>
      ) : current ? (
        <button type="button" className="link-btn" onClick={() => keep(presets.filter((p) => p.name !== current.name))}>
          Delete “{current.name}”
        </button>
      ) : (
        <button type="button" className="link-btn" onClick={() => setNaming("")}>
          Save these filters
        </button>
      )}
    </div>
  );
}
