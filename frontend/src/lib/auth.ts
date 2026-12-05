import { api, ApiError, NetworkError } from "./api";
import { db, getMeta, setMeta, type User, type Verifier } from "./db";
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
  user: { id: string; permissions: Record<string, string | null> };
}

/** Log in with PIN. Online against the hub when reachable; otherwise against the cached verifier. */
export async function loginWithPin(user: User, pin: string): Promise<"online" | "offline"> {
  await guardLocalLock(user.id);
  try {
    const res = await api<PinResponse>("auth/pin-login/", { body: { user_id: user.id, pin }, auth: "device", timeoutMs: 6000 });
    await saveVerifier(user.id, pin);
    await setMeta(`lock:${user.id}`, { failures: 0, until: 0 });
    const fresh = { ...user, permissions: res.user.permissions };
    await db.users.put(fresh);
    session.set({ user: fresh, jwt: res.access, lastActivity: Date.now() });
    return "online";
  } catch (e) {
    if (e instanceof ApiError) {
      if (e.status === 401 || e.status === 403) await recordFailure(user.id);
      throw e;
    }
    if (!(e instanceof NetworkError)) throw e;
  }
  if (!(await checkOffline(user.id, pin))) {
    await recordFailure(user.id);
    throw new Error("Incorrect PIN");
  }
  await setMeta(`lock:${user.id}`, { failures: 0, until: 0 });
  session.set({ user, jwt: null, lastActivity: Date.now() });
  return "offline";
}

/** Verify a manager's PIN for an approval. Returns whether they hold `permission`. */
export async function verifyApprover(approver: User, pin: string, permission: string): Promise<boolean> {
  await guardLocalLock(approver.id);
  try {
    const res = await api<{ authorized: boolean; user: { permissions: Record<string, string | null> } }>("auth/verify-pin/", {
      body: { user_id: approver.id, pin, permission },
      auth: "device",
      timeoutMs: 6000,
    });
    await saveVerifier(approver.id, pin);
    await db.users.put({ ...approver, permissions: res.user.permissions });
    return res.authorized;
  } catch (e) {
    if (e instanceof ApiError) {
      if (e.status === 401 || e.status === 403) await recordFailure(approver.id);
      throw e;
    }
    if (!(e instanceof NetworkError)) throw e;
  }
  if (!(await checkOffline(approver.id, pin))) {
    await recordFailure(approver.id);
    throw new Error("Incorrect PIN");
  }
  return permission in approver.permissions;
}

export function logout() {
  session.set({ user: null, jwt: null });
}
