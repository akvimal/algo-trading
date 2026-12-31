import { useSearchParams } from "react-router-dom";
import type { DisciplineV2, MistakeSummary, Performance } from "../../api/types";
import type { Resource } from "../../hooks/useResource";
import { CredentialsShelf } from "../../components/CredentialsShelf";
import { DisciplineCard } from "../../components/DisciplineCard";
import { MistakeCostCard } from "../../components/MistakeCostCard";
import { Signed } from "../../components/bits";
import { Stat } from "../../components/Stat";
import { TradeListItem } from "../../components/TradeListItem";
import { formatInr, formatPct, formatPnl } from "../../format";
import { bySetup, unreviewed, type Trade } from "../portfolioModel";
import { useReviewReminders } from "../../hooks/useReviewReminders";

type Props = { perf: Resource<Performance>; discipline: Resource<DisciplineV2>; mistakes: Resource<MistakeSummary>; trades: Trade[]; onPlan?: ReadonlySet<string>; onSaved: () => void };

type Section = "journal" | "discipline" | "costs";

/** Review is three short pages instead of one long one: the trades to review, the discipline score, and what trading costs. */
export function ReviewTab({ perf, discipline, mistakes, trades, onPlan, onSaved }: Props) {
  const [params, setParams] = useSearchParams();
  const p = perf.data?.performance ?? null;
  const manual = trades.filter((t) => t.manual && !t.autoTraded);
  const reminders = useReviewReminders();
  const owed = reminders ? unreviewed(trades, onPlan) : [];
  // Trades that went to plan are cleared without a review; a note on one is optional.
  const planned = reminders ? manual.filter((t) => t.rootCause == null && onPlan?.has(t.id)) : [];
  // With reminders off the journal is just the recent trades, each still open to a review.
  const listed = reminders ? owed : manual;
  const setups = bySetup(manual);

  // With trades waiting, that is what the person came to do; otherwise start at the score.
  const requested = params.get("section");
  const section: Section = requested === "journal" || requested === "discipline" || requested === "costs" ? requested : owed.length > 0 ? "journal" : "discipline";
  const pick = (next: Section) => {
    const q = new URLSearchParams(params);
    q.set("section", next);
    setParams(q, { replace: true });
  };
  const SECTIONS: { id: Section; label: string }[] = [
    { id: "journal", label: owed.length > 0 ? `To review (${owed.length})` : "Journal" },
    { id: "discipline", label: "Discipline" },
    { id: "costs", label: "Costs and setups" },
  ];

  return (
    <div className="stack">
      <div className="chips" role="group" aria-label="Review sections">
        {SECTIONS.map((s) => (
          <button key={s.id} aria-pressed={section === s.id} onClick={() => pick(s.id)}>
            {s.label}
          </button>
        ))}
      </div>

      {section === "journal" && (
        <div className="card" data-testid="review-journal">
          <h2 className="section-title" style={{ margin: "0 0 8px" }}>{owed.length > 0 ? "To review" : "Journal"}</h2>
          {reminders && (
            <p style={{ marginTop: 0 }}>
              {owed.length === 0 ? "Every closed trade is reviewed." : `${owed.length} of ${manual.length} closed trades still need a review.`}
            </p>
          )}
          {listed.slice(0, 8).map((t) => (
            <TradeListItem key={t.id} trade={t} onSaved={onSaved} cta={reminders ? "tap to review" : "open"} />
          ))}
          {owed.length > 8 && <p className="faint" style={{ margin: "8px 0 0", fontSize: 12 }}>Showing the 8 most recent. Review these and the rest appear.</p>}
          {planned.length > 0 && (
            <details data-testid="review-on-plan" style={{ marginTop: 12 }}>
              <summary className="dim" style={{ cursor: "pointer" }}>
                {planned.length} went to plan: no review needed
              </summary>
              <p className="faint" style={{ margin: "6px 0", fontSize: 12 }}>A stop and a target set, reward-to-risk at your minimum and nothing found wrong. Add a note if you want one.</p>
              {planned.slice(0, 8).map((t) => (
                <TradeListItem key={t.id} trade={t} onSaved={onSaved} cta="add a note (optional)" />
              ))}
            </details>
          )}
        </div>
      )}

      {section === "discipline" && (
        <>
          <DisciplineCard resource={discipline} />
          {discipline.data && <CredentialsShelf credentials={discipline.data.credentials ?? []} />}
        </>
      )}

      {section === "costs" && (
        <>
          {p && (
            <div className="card">
              <h2 className="section-title" style={{ margin: "0 0 10px" }}>
                What trading costs you
              </h2>
              <div className="stats">
                <Stat label="Result before costs" value={formatPnl(p.gross_pnl)} />
                <Stat label="Charges and taxes" value={formatInr(p.total_charges)} />
                <Stat label="Slippage" value={formatInr(p.total_slippage)} hint="the gap between the price you wanted and got" />
                <Stat label="Result after costs" value={<Signed value={p.total_pnl} text={formatPnl(p.total_pnl)} />} />
                <Stat label="Worst trade" value={formatPnl(p.worst_trade)} />
                <Stat label="Longest losing run" value={p.max_consecutive_losses} hint="trades in a row" />
              </div>
            </div>
          )}

          {mistakes.data && <MistakeCostCard summary={mistakes.data} />}

          <h2 className="section-title">By setup</h2>
          {setups.length === 0 ? (
            <div className="card dim">Tag your trades with a setup on the ticket and the results are grouped here.</div>
          ) : (
            <div className="card table-scroll">
              <table className="t">
                <thead>
                  <tr>
                    <th>Setup</th>
                    <th>Trades</th>
                    <th>Win rate</th>
                    <th>Average</th>
                  </tr>
                </thead>
                <tbody>
                  {setups.map((s) => (
                    <tr key={s.tag}>
                      <td>{s.tag}</td>
                      <td className="num">{s.trades}</td>
                      <td className="num">{formatPct(s.winRatePct, 0)}</td>
                      <td>
                        <Signed value={s.avgPnl} text={formatPnl(s.avgPnl)} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
