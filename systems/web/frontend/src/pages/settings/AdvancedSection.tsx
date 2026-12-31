import { useState } from "react";
import { getReviewReminders, saveReviewReminders } from "../../api/settings";
import { loadAutoTraderVisible, saveAutoTraderVisible } from "../../autotrader/model";
import { useResource } from "../../hooks/useResource";

/** Power-user features that stay out of the way until asked for (a per-browser preference, off by default), and the switch for the
 * trade-review reminders (saved on the account, on by default). */
export function AdvancedSection() {
  const [autoTraderVisible, setAutoTraderVisible] = useState(loadAutoTraderVisible);

  const reminders = useResource(getReviewReminders, []);
  const [failed, setFailed] = useState(false);

  async function toggleReminders(v: boolean) {
    setFailed(false);
    try {
      await saveReviewReminders(v);
      reminders.reload();
    } catch {
      setFailed(true);
    }
  }

  function toggle(v: boolean) {
    setAutoTraderVisible(v);
    saveAutoTraderVisible(v);
  }

  return (
    <div className="stack">
      <div className="card">
        <label className="check" htmlFor="review-reminders" style={{ alignItems: "flex-start" }}>
          <input id="review-reminders" type="checkbox" checked={reminders.data === true} disabled={reminders.data === null} onChange={(e) => void toggleReminders(e.target.checked)} />
          <span>
            <strong style={{ color: "var(--text)" }}>Remind me to review closed trades</strong>
            <span className="faint" style={{ display: "block", fontSize: 13, marginTop: 2 }}>
              The "to review" counts, banner and inbox to-do. Off only hides the reminders: you can still review any trade, and your discipline score still counts the ones you have not.
            </span>
          </span>
        </label>
        {failed && <p role="alert" style={{ margin: "8px 0 0" }}>Could not save. Try again.</p>}
      </div>
      <div className="card">
        <label className="check" htmlFor="show-autotrader" style={{ alignItems: "flex-start" }}>
          <input id="show-autotrader" type="checkbox" checked={autoTraderVisible} onChange={(e) => toggle(e.target.checked)} />
          <span>
            <strong style={{ color: "var(--text)" }}>Show the auto-trader on Trade</strong>
            <span className="faint" style={{ display: "block", fontSize: 13, marginTop: 2 }}>
              Adds a card under the chart for an index, gold, crude, Bitcoin or Ether that can watch a SuperTrend flip and place orders on its own, on its own practice account. Off by default. Turning
              this off again only hides the card — it does not pause an auto-trader that is already armed.
            </span>
          </span>
        </label>
      </div>
    </div>
  );
}
