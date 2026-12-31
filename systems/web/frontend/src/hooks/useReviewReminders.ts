import { getReviewReminders } from "../api/settings";
import { useResource } from "./useResource";

let lastKnown = true;

/** Whether to nag about unreviewed trades. The last answer stands while the next is loading, so switched-off reminders do not flash on
 * every screen; on if it has never been read. */
export function useReviewReminders(): boolean {
  const setting = useResource(getReviewReminders, []);
  if (setting.data !== null) lastKnown = setting.data;
  return lastKnown;
}
