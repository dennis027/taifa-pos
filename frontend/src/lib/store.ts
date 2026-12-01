import { useSyncExternalStore } from "react";
import type { User } from "./db";

/** Tiny observable store (session + sync status) without a dependency. */
export function createStore<T extends object>(initial: T) {
  let state = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => state,
    set(patch: Partial<T>) {
      state = { ...state, ...patch };
      listeners.forEach((l) => l());
    },
    subscribe(l: () => void) {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    use<S>(selector: (s: T) => S): S {
      // eslint-disable-next-line react-hooks/rules-of-hooks
      return useSyncExternalStore(this.subscribe, () => selector(state));
    },
  };
}

export interface Session {
  user: User | null;
  jwt: string | null;
  lastActivity: number;
  theme: "dark" | "light";
}

const savedTheme = (() => {
  try {
    return (localStorage.getItem("taifa-theme") as "dark" | "light") || "light";
  } catch {
    return "light";
  }
})();

export const session = createStore<Session>({ user: null, jwt: null, lastActivity: Date.now(), theme: savedTheme });

export function can(code: string, user: User | null = session.get().user): boolean {
  return !!user && code in user.permissions;
}

/** Numeric limit for a permission (e.g. max discount %). null = unlimited, undefined = not granted. */
export function limitOf(code: string, user: User | null = session.get().user): number | null | undefined {
  if (!user || !(code in user.permissions)) return undefined;
  const v = user.permissions[code];
  return v === null ? null : Number(v);
}

export interface SyncState {
  hubReachable: boolean;
  syncing: boolean;
  pending: number;
  rejected: number;
  lastSyncAt: string | null;
  lastError: string | null;
  openAlerts: number;
}
export const syncState = createStore<SyncState>({
  hubReachable: navigator.onLine,
  syncing: false,
  pending: 0,
  rejected: 0,
  lastSyncAt: null,
  lastError: null,
  openAlerts: 0,
});

export interface Toast {
  id: number;
  text: string;
  kind: "ok" | "warn" | "bad" | "info";
}
export const toasts = createStore<{ items: Toast[] }>({ items: [] });
let toastId = 0;
export function toast(text: string, kind: Toast["kind"] = "info") {
  const id = ++toastId;
  toasts.set({ items: [...toasts.get().items, { id, text, kind }] });
  setTimeout(() => toasts.set({ items: toasts.get().items.filter((t) => t.id !== id) }), kind === "bad" ? 7000 : 3500);
}
