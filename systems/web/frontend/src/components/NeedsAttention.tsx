import { Link } from "react-router-dom";
import { api } from "../api/http";
import type { Jobs, ManualSession } from "../api/types";
import { useIsAdmin } from "../auth/AuthContext";
import { useResource } from "../hooks/useResource";
import { tokenState } from "../layout/statusBarModel";
import { needsAttention } from "../pages/jobsModel";

/** What is waiting on the person, at the top of the home page: the data token, failed jobs (admins) and trades not yet reviewed.
 * Draws nothing when there is nothing, and a source that cannot be read is left out rather than reported as a problem. */
export function NeedsAttention({ sessions }: { sessions: ManualSession[] }) {
  const isAdmin = useIsAdmin();
  const token = useResource(() => api<{ token_expires_at: string | null }>("marketData", "/dhan/token-expiry").catch(() => null), []);
  const jobs = useResource(() => api<Jobs>("marketData", "/jobs?recent=1").catch(() => null), [], { enabled: isAdmin });

  const state = tokenState(token.data?.token_expires_at);
  const failed = Array.isArray(jobs.data?.jobs) ? jobs.data.jobs.filter(needsAttention) : [];
  const unreviewed = sessions.reduce((n, s) => n + s.unreviewed, 0);

  const items: { key: string; to: string; text: string }[] = [];
  if (state && state.tone !== "ok") items.push({ key: "token", to: "/settings", text: state.tone === "bad" ? "The Dhan token has expired: live prices are off." : `The Dhan token runs out soon (${state.label.replace("token ", "")} left).` });
  if (failed.length) items.push({ key: "jobs", to: "/more/jobs", text: failed.length === 1 ? `${failed[0].label}: the last run did not finish.` : `${failed.length} background jobs did not finish their last run.` });
  if (unreviewed) items.push({ key: "review", to: "/performance?tab=review&section=journal", text: `${unreviewed} trade${unreviewed === 1 ? "" : "s"} from your recent sessions not reviewed yet.` });
  if (!items.length) return null;

  return (
    <div className="card" role="group" aria-label="Needs attention">
      <strong>Needs attention</strong>
      {items.map((i) => (
        <Link key={i.key} className="list-row" to={i.to}>
          <span>{i.text}</span>
          <span className="faint" aria-hidden="true">
            ›
          </span>
        </Link>
      ))}
    </div>
  );
}
