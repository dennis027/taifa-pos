import { getMeta } from "./db";
import { session } from "./store";

export class ApiError extends Error {
  constructor(public status: number, message: string, public body?: unknown) {
    super(message);
  }
}
/** Thrown when the hub cannot be reached at all (no LAN / server down). */
export class NetworkError extends Error {}

export async function baseUrl(): Promise<string> {
  return (await getMeta<string>("serverUrl", "")).replace(/\/$/, "");
}

interface Opts {
  method?: string;
  body?: unknown;
  auth?: "device" | "user" | "both" | "none";
  timeoutMs?: number;
  query?: Record<string, string | undefined>;
  base?: string;
  raw?: boolean;
}

export async function api<T = unknown>(path: string, opts: Opts = {}): Promise<T> {
  const base = opts.base ?? (await baseUrl());
  const headers: Record<string, string> = { Accept: "application/json" };
  const auth = opts.auth ?? "both";
  if (auth === "device" || auth === "both") {
    const token = await getMeta<string>("deviceToken", "");
    if (token) headers["X-Device-Token"] = token;
  }
  if (auth === "user" || auth === "both") {
    const jwt = session.get().jwt;
    if (jwt) headers.Authorization = `Bearer ${jwt}`;
  }
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const qs = opts.query
    ? "?" + new URLSearchParams(Object.entries(opts.query).filter(([, v]) => v !== undefined) as [string, string][]).toString()
    : "";
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeoutMs ?? 10000);
  let res: Response;
  try {
    res = await fetch(`${base}/api/${path}${qs}`, {
      method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: ctrl.signal,
    });
  } catch (e) {
    throw new NetworkError(e instanceof Error ? e.message : "Network error");
  } finally {
    clearTimeout(timer);
  }
  if (opts.raw) return res as unknown as T;
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const d = data as Record<string, unknown> | null;
    let msg = res.statusText;
    if (d && typeof d === "object") {
      const first = d.detail ?? Object.values(d)[0];
      msg = Array.isArray(first) ? String(first[0]) : String(first ?? msg);
    }
    throw new ApiError(res.status, msg, data);
  }
  return data as T;
}
