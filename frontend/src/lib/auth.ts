import { api, ApiError, NetworkError } from "./api";
import { db, getMeta, nextCounter, setMeta, type User, type Verifier } from "./db";
import { uuidv7 } from "./ids";
import { session } from "./store";

const ITERATIONS = 150_000;
const OFFLINE_VALIDITY_MS = 7 * 24 * 3600 * 1000;
const MAX_LOCAL_FAILURES = 5;
const LOCAL_LOCK_MS = 5 * 60 * 1000;

const b64 = (buf: ArrayBuffer | Uint8Array) => btoa(String.fromCharCode(...new Uint8Array(buf)));
const unb64 = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

async function derive(pin: string, salt: Uint8Array, iterations: number): Promise<string> {
  if (!crypto.subtle) throw new Error("Secure context required (use https or localhost)");
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(pin), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, key, 256);
  return b64(bits);
}

/** After a successful ONLINE check, store a salted PBKDF2 verifier so this user can log in offline. */
async function saveVerifier(userId: string, pin: string) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  await db.verifiers.put({ userId, salt: b64(salt), hash: await derive(pin, salt, ITERATIONS), iterations: ITERATIONS, savedAt: Date.now() });
}

/**
 * Verifier for a PIN an administrator set on this device (new staff, PIN reset) — so that person can log in here
 * at once, even offline. Computed outside the IndexedDB transaction that stores it (WebCrypto would end it).
 */
export async function makeVerifier(userId: string, pin: string): Promise<Verifier> {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  return { userId, salt: b64(salt), hash: await derive(pin, salt, ITERATIONS), iterations: ITERATIONS, savedAt: Date.now() };
}

async function checkOffline(userId: string, pin: string): Promise<boolean> {
  const v = await db.verifiers.get(userId);
  if (!v) throw new Error("This user has not logged in on this device before — connect to the hub once to enable offline login");
  if (Date.now() - v.savedAt > OFFLINE_VALIDITY_MS) throw new Error("Offline login expired — connect to the hub to log in");
  const hash = await derive(pin, unb64(v.salt), v.iterations);
  return hash === v.hash;
}

async function guardLocalLock(userId: string) {
  const lock = await getMeta<{ failures: number; until: number }>(`lock:${userId}`, { failures: 0, until: 0 });
  if (lock.until > Date.now()) {
    throw new Error(`Too many wrong PINs. Try again at ${new Date(lock.until).toLocaleTimeString()}`);
  }
  return lock;
}
async function recordFailure(userId: string) {
  const lock = await getMeta<{ failures: number; until: number }>(`lock:${userId}`, { failures: 0, until: 0 });
  const failures = lock.failures + 1;
  await setMeta(`lock:${userId}`, failures >= MAX_LOCAL_FAILURES ? { failures: 0, until: Date.now() + LOCAL_LOCK_MS } : { failures, until: 0 });
}

interface PinResponse {
  access: string;
  event_token: string;
  user: { id: string; username: string; name: string; pin_stamp: string; permissions: Record<string, string | null> };
}

/** Identify the staff member from their PIN. Online against the hub, otherwise against cached verifiers. */
export async function loginWithPin(pin: string, staff: User[]): Promise<"online" | "offline"> {
  let onlineFailure: NetworkError | null = null;
  try {
    // Render's free instance may need 30–60 seconds to wake after inactivity.
    const res = await api<PinResponse>("auth/pin-login/", { body: { pin }, auth: "device", timeoutMs: 90000 });
    const cached = await db.users.get(res.user.id);
    const fresh: User = {
      ...cached,
      id: res.user.id,
      username: res.user.username,
      name: res.user.name,
      pin_stamp: res.user.pin_stamp,
      is_active: true,
      has_pin: true,
      permissions: res.user.permissions,
    };
    await saveVerifier(fresh.id, pin);
    await setMeta(`lock:${fresh.id}`, { failures: 0, until: 0 });
    await db.transaction("rw", [db.meta, db.outbox], async () => {
      const previousStamp = await getMeta<string>(`eventTokenStamp:${fresh.id}`, "");
      await setMeta(`eventToken:${fresh.id}`, res.event_token);
      await setMeta(`eventTokenStamp:${fresh.id}`, res.user.pin_stamp);
      // Refresh proofs for this user's queued events when the verifier is unchanged.
      // An empty previous stamp means these events predate signed actor proofs.
      const queued = await db.outbox.where("status").equals("pending").toArray();
      for (const event of queued) {
        if (event.actor_user_id === fresh.id && (!previousStamp || previousStamp === res.user.pin_stamp)) {
          await db.outbox.update(event.device_seq, { actor_token: res.event_token });
        }
      }
      // Older clients may already have had unsigned events rejected and recorded by
      // the hub. Re-submit only proof-related failures after this user signs in
      // online; use new IDs/sequences because the hub permanently records rejects.
      const rejected = await db.outbox.where("status").equals("rejected").toArray();
      for (const event of rejected.sort((a, b) => a.device_seq - b.device_seq)) {
        const proofFailure = event.reason === "Missing, invalid or expired actor authentication proof"
          || event.reason === "Actor authentication proof does not match this user and device";
        if (event.actor_user_id !== fresh.id || !proofFailure) continue;
        await db.outbox.delete(event.device_seq);
        await db.outbox.add({
          ...event,
          device_seq: await nextCounter("deviceSeq"),
          event_id: uuidv7(),
          actor_token: res.event_token,
          status: "pending",
          attempts: 0,
          reason: undefined,
        });
      }
    });
    await db.users.put(fresh);
    session.set({ user: fresh, jwt: res.access, lastActivity: Date.now() });
    return "online";
  } catch (e) {
    if (e instanceof ApiError) {
      throw e;
    }
    if (!(e instanceof NetworkError)) throw e;
    onlineFailure = e;
  }

  await guardLocalLock("anonymous-login");
    if (onlineFailure && navigator.onLine) {
      throw new Error(`Could not reach the hub to verify this PIN. The hosted service may be waking; wait a minute and try again. (${onlineFailure.message})`);
    }
  const matches: User[] = [];
  let unavailable: Error | null = null;
  for (const user of staff.filter((u) => u.is_active && u.has_pin)) {
    try {
      if (await checkOffline(user.id, pin)) matches.push(user);
    } catch (e) {
      unavailable ??= e as Error;
    }
  }
  if (matches.length > 1) throw new Error("This PIN matches more than one staff member. Connect to the hub and ask an administrator to change one.");
  if (!matches.length) {
    if (unavailable) throw unavailable;
    await recordFailure("anonymous-login");
    throw new Error("Incorrect PIN");
  }
  const user = matches[0];
  await guardLocalLock(user.id);
  await setMeta("lock:anonymous-login", { failures: 0, until: 0 });
  await setMeta(`lock:${user.id}`, { failures: 0, until: 0 });
  session.set({ user, jwt: null, lastActivity: Date.now() });
  return "offline";
}

/** Ask the hub to verify a manager PIN and issue a one-use approval bound to this action. */
export async function verifyApprover(approver: User, pin: string, permission: string, reason: string,
  subject: { type: string; id: string }): Promise<string | null> {
  await guardLocalLock(approver.id);
  try {
    const res = await api<{ authorized: boolean; approval_id?: string; user: { permissions: Record<string, string | null> } }>("auth/verify-pin/", {
      body: { user_id: approver.id, pin, permission, reason, subject_type: subject.type, subject_id: subject.id },
      auth: "both",
      timeoutMs: 6000,
    });
    await saveVerifier(approver.id, pin);
    await db.users.put({ ...approver, permissions: res.user.permissions });
    return res.authorized ? res.approval_id ?? null : null;
  } catch (e) {
    if (e instanceof ApiError) {
      if (e.status === 401 || e.status === 403) await recordFailure(approver.id);
      throw e;
    }
    if (e instanceof NetworkError) throw new Error("Manager approvals need a live connection so the hub can verify and record them");
    throw e;
  }
}

export function logout() {
  session.set({ user: null, jwt: null });
}
