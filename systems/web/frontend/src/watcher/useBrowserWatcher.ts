// Runs the watcher for as long as the app is open in this browser: one tab only (Web Locks), in a worker.
import { useEffect, useSyncExternalStore } from "react";
import { getToken } from "../auth/token";
import { SERVICE_URLS } from "../config";
import type { StartMessage, WorkerMessage } from "./worker";

export type WatcherState = {
  enabled: boolean;
  phase: "off" | "waiting" | "running" | "unsupported";
  connected: boolean;
  lastBar: Record<string, number>;
  error: string | null;
};

const KEY = "web.browserWatcher";
const stored = () => {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch {
    return false;
  }
};

let state: WatcherState = { enabled: stored(), phase: "off", connected: false, lastBar: {}, error: null };
const listeners = new Set<() => void>();
function update(patch: Partial<WatcherState>) {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => void listeners.delete(l);
};

export const useWatcherState = () => useSyncExternalStore(subscribe, () => state);

/** The switch for this browser. Asks for notification permission the first time it is turned on. */
export function setWatcherEnabled(enabled: boolean) {
  try {
    localStorage.setItem(KEY, enabled ? "on" : "off");
  } catch {
    /* it will not survive a reload */
  }
  if (enabled && typeof Notification !== "undefined" && Notification.permission === "default") void Notification.requestPermission();
  update({ enabled });
}

export function useBrowserWatcher(isAdmin: boolean) {
  const { enabled } = useWatcherState();
  useEffect(() => {
    if (!enabled || !isAdmin) return;
    if (typeof Worker === "undefined" || !navigator.locks) {
      update({ phase: "unsupported" });
      return;
    }
    let stopped = false;
    let worker: Worker | null = null;
    let release: () => void = () => {};
    let wake: { release(): Promise<void> } | null = null;
    const abort = new AbortController();
    // Keeps the screen on while this tab is visible; the browser drops it when the tab is hidden.
    const stayAwake = async () => {
      if (!worker || document.visibilityState !== "visible") return;
      wake = await navigator.wakeLock?.request("screen").catch(() => null) ?? null;
    };
    update({ phase: "waiting", error: null });
    navigator.locks
      .request("traderight-watcher", { signal: abort.signal }, () => {
        if (stopped) return;
        worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
        worker.onmessage = ({ data }: MessageEvent<WorkerMessage>) => {
          if (data.type === "processed") update({ lastBar: { ...state.lastBar, [data.symbol]: data.barT } });
          else if (data.type === "failed") update({ error: data.message });
          else if (data.type === "connected") update({ connected: data.connected });
          else if (typeof Notification !== "undefined" && Notification.permission === "granted") new Notification("Setup watcher", { body: data.text });
        };
        worker.onerror = () => update({ error: "the watcher stopped unexpectedly; turn it off and on" });
        const start: StartMessage = { token: getToken() ?? "", marketData: SERVICE_URLS.marketData, watcher: SERVICE_URLS.watcher };
        worker.postMessage(start);
        update({ phase: "running" });
        void stayAwake();
        return new Promise<void>((resolve) => (release = resolve));
      })
      .catch(() => {}); // aborted while waiting for another tab
    document.addEventListener("visibilitychange", stayAwake);
    return () => {
      stopped = true;
      abort.abort();
      worker?.terminate();
      release();
      void wake?.release().catch(() => {});
      document.removeEventListener("visibilitychange", stayAwake);
      update({ phase: "off", connected: false });
    };
  }, [enabled, isAdmin]);
}
