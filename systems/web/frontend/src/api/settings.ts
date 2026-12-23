import { api } from "./http";
import type { Account, Book, Credentials, Ltp, Segment } from "./types";
import type { KeyField } from "../pages/settingsModel";

/** The USD/INR rate crypto trades are sized and credited at: set by hand, null until it is. */
export const getReviewReminders = () => api<{ review_reminders?: boolean }>("execution", "/settings").then((s) => s.review_reminders !== false);
export const saveReviewReminders = (review_reminders: boolean) => api<unknown>("execution", "/settings", { method: "PUT", json: { review_reminders } });
export const getUsdInr = () => api<{ usdinr_rate: number | null }>("execution", "/settings").then((s) => s.usdinr_rate);
export const saveUsdInr = (usdinr_rate: number) => api<{ usdinr_rate: number | null }>("execution", "/settings", { method: "PUT", json: { usdinr_rate } });

/** The query string that names a book; nothing for the everyday one, so its URLs are what they always were. */
const bookQuery = (book: Book) => (book === "positional" ? "?book=positional" : "");

export const getAccounts = (book: Book = "intraday") => api<Account[]>("execution", `/accounts${bookQuery(book)}`);

/** Partial update: only the keys present are changed; an explicit null clears a limit. */
export const updateAccount = (segment: Segment, patch: Record<string, unknown>, book: Book = "intraday") =>
  api<Account>("execution", `/accounts/${segment}${bookQuery(book)}`, { method: "PUT", json: patch });

/** Sets the balance back to the starting balance and starts a new equity curve. */
export const resetAccount = (segment: Segment, book: Book = "intraday") => api<Account>("execution", `/accounts/${segment}/reset${bookQuery(book)}`, { method: "POST" });

export const getCredentials = () => api<Credentials>("accounts", "/credentials");

/** The secrets are write-only: the server never sends them back, only whether they are set. */
export const saveCredentials = async (patch: Partial<Record<KeyField, string>>) => {
  const saved = await api<Credentials>("accounts", "/credentials", { method: "PUT", json: patch });
  // market-data keeps each person's keys for 5 minutes: tell it to drop them, or the next live-data check still sends the old token. Best effort.
  try {
    await api("marketData", "/dhan/forget-my-credentials", { method: "POST" });
  } catch {
    /* the keys are saved either way; the old copy just expires on its own */
  }
  return saved;
};

/** "Do live prices work for me?": one real quote, on whichever keys the platform uses for this
 * person. It proves the connection end to end without placing anything. */
export const checkLiveData = () => api<Ltp>("marketData", "/quotes/ltp?exchange=NSE&symbol=RELIANCE");

// ---- the platform's Dhan token (admin only): the one the background jobs, shared feed and option-chain reads use. It comes from the Dhan token the
// owner saved above (the first admin's), is renewed automatically, and the renewed token is saved back, so there is only one copy.

export type PlatformToken = { token_expires_at: string | null; has_access_token: boolean; dhan_client_id: string | null };
export type PlatformTokenResult = { adopted?: boolean; reason?: string; renewed?: boolean; saved_back_to_settings?: boolean; token_expires_at?: string | null };

export const getPlatformToken = () => api<PlatformToken>("marketData", "/dhan/token-status");
/** Use the token saved on this page now, instead of waiting for the periodic check (only if it outlives the one in use). */
export const refreshPlatformToken = () => api<PlatformTokenResult>("marketData", "/dhan/refresh", { method: "POST" });
/** Renew with Dhan for a fresh 24 hours (works only while the token is still valid) and save the renewed token back. */
export const renewPlatformToken = () => api<PlatformTokenResult>("marketData", "/dhan/renew-token", { method: "POST" });
