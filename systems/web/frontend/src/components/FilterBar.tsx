import type { ReactNode } from "react";

export type ActiveFilter = { label: string; value: string; clear: () => void };

/** The less used filters, folded behind one button so results sit higher. Whatever is filtering stays on screen as a chip to remove it. */
export function FilterBar({ active, onClearAll, children }: { active: ActiveFilter[]; onClearAll: () => void; children: ReactNode }) {
  return (
    <div className="filter-bar">
      <details className="filter-more">
        <summary className="btn btn-small">Filters{active.length > 0 ? ` (${active.length})` : ""}</summary>
        <div className="filters">{children}</div>
      </details>
      {active.map((f) => (
        <button key={f.label} className="filter-chip" aria-label={`Remove filter ${f.label}`} onClick={f.clear}>
          {f.label}: {f.value} <span aria-hidden="true">×</span>
        </button>
      ))}
      {active.length > 1 && (
        <button className="link-btn" onClick={onClearAll}>
          Clear all
        </button>
      )}
    </div>
  );
}
