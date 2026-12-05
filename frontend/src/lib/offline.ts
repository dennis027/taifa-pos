import { NetworkError } from "./api";
import { db, getMeta, setMeta, type User } from "./db";
import { emit, type NewEvent } from "./events";
import { session, syncState } from "./store";

/**
 * Back-office changes (items, stock levels, staff, counts, shift reviews) work with or without a connection:
 *  - online: call the API, so mistakes (e.g. a duplicate name) are reported straight away;
 *  - offline, or if the call cannot reach the server: queue the same change as a sync event and update this
 *    device's copy at once. The server checks it again when it arrives; refusals show under Settings → Rejected.
 */
export async function saveChange(opts: {
  online: () => Promise<unknown>;
  event: NewEvent;
  /** Update this device's copy for the queued case (runs in the same transaction as the queued event). */
  apply?: () => Promise<void>;
}): Promise<"saved" | "queued"> {
  const canCall = syncState.get().hubReachable && !!session.get().jwt;
  if (canCall) {
    try {
      await opts.online();
      return "saved";
    } catch (e) {
      if (!(e instanceof NetworkError)) throw e;
    }
  }
  await emit([opts.event], opts.apply);
  return "queued";
}

/** Toast text for a change that was queued rather than saved on the server. */
export const QUEUED = "Saved on this device — it will be sent when the connection is back";

/** Responses cached for offline viewing (reports, shift reviews, stock counts, staff list). */
export async function cached<T>(key: string, load: () => Promise<T>): Promise<{ data: T; savedAt: string | null; offline: boolean }> {
  const canCall = syncState.get().hubReachable && !!session.get().jwt;
  if (canCall) {
    try {
      const data = await load();
      const savedAt = new Date().toISOString();
      await setMeta(`cache:${key}`, { data, savedAt });
      return { data, savedAt, offline: false };
    } catch (e) {
      if (!(e instanceof NetworkError)) throw e;
    }
  }
  const hit = await getMeta<{ data: T; savedAt: string } | null>(`cache:${key}`, null);
  if (!hit) throw new NetworkError("Not available offline yet — open this page once while online");
  return { data: hit.data, savedAt: hit.savedAt, offline: true };
}

export async function updateCached<T>(key: string, fn: (data: T) => T) {
  const hit = await getMeta<{ data: T; savedAt: string } | null>(`cache:${key}`, null);
  if (hit) await setMeta(`cache:${key}`, { ...hit, data: fn(hit.data) });
}

/** Permissions for a job, as last sent by the server (for staff added on this device while offline). */
export async function rolePermissions(role: string): Promise<User["permissions"]> {
  const all = await getMeta<Record<string, User["permissions"]>>("rolePermissions", {});
  if (all[role] && Object.keys(all[role]).length) return all[role];
  // Not sent yet (device last synced with an older server): copy someone with the same job.
  const same = (await db.users.toArray()).find((u) => u.is_active && roleOf(u.permissions) === role);
  return same?.permissions ?? {};
}

export const roleOf = (p: User["permissions"]) =>
  "admin.users" in p ? "Administrator" : "pos.access" in p ? "Waiter" : "inventory.receive" in p || "inventory.count" in p ? "Storekeeper" : "";

export const offlineNote = (savedAt: string | null) =>
  savedAt ? `Offline — showing what this device saved on ${new Date(savedAt).toLocaleString()}` : "Offline";

