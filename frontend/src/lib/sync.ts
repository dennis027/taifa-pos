import { api, ApiError, NetworkError } from "./api";
import { db, getMeta, setMeta, type OrderDoc, type OutboxEvent, type ShiftDoc } from "./db";
import { setEmitListener } from "./events";
import { toCents } from "./money";
import { syncState, toast } from "./store";

const BATCH = 100;
const INTERVAL_MS = 15000;

interface PushResult {
  event_id: string;
  status: "accepted" | "accepted_with_alert" | "duplicate" | "rejected" | "retry";
  reason?: string;
  alerts?: { kind: string; message: string }[];
}

let running: Promise<void> | null = null;
let timer: ReturnType<typeof setTimeout> | null = null;

export function scheduleSync(delay = 400) {
  if (timer) clearTimeout(timer);
  timer = setTimeout(() => void syncNow(), delay);
}

export async function refreshCounts() {
  const [pending, rejected] = await Promise.all([
    db.outbox.where("status").equals("pending").count(),
    db.outbox.where("status").equals("rejected").count(),
  ]);
  syncState.set({ pending, rejected });
}

/** Push pending events, then pull changes. Safe to call any time; runs one at a time. */
export function syncNow(): Promise<void> {
  if (!running) {
    running = (async () => {
      syncState.set({ syncing: true });
      try {
        if (!(await getMeta<string>("deviceToken", ""))) return;
        await push();
        await pull();
        syncState.set({ hubReachable: true, lastSyncAt: new Date().toISOString(), lastError: null });
      } catch (e) {
        const offline = e instanceof NetworkError;
        syncState.set({ hubReachable: !offline, lastError: offline ? null : (e as Error).message });
        if (e instanceof ApiError && e.status === 401) toast("This device is no longer registered — contact a manager", "bad");
      } finally {
        await refreshCounts();
        syncState.set({ syncing: false });
        running = null;
      }
    })();
  }
  return running;
}

async function push() {
  for (let round = 0; round < 50; round++) {
    const batch = await db.outbox.where("status").equals("pending").limit(BATCH).sortBy("device_seq");
    if (!batch.length) return;
    const res = await api<{ results: PushResult[] }>("sync/push/", {
      body: {
        sent_at: new Date().toISOString(),
        events: batch.map(({ device_seq, event_id, type, occurred_at, actor_user_id, actor_token, payload }) => ({
          device_seq, event_id, type, occurred_at, actor_user_id, actor_token, payload,
        })),
      },
      auth: "device",
      timeoutMs: 30000,
    });
    let progressed = false;
    await db.transaction("rw", db.outbox, async () => {
      for (const r of res.results) {
        const ev = batch.find((b) => b.event_id === r.event_id);
        if (!ev) continue;
        if (r.status === "accepted" || r.status === "accepted_with_alert" || r.status === "duplicate") {
          await db.outbox.delete(ev.device_seq);
          progressed = true;
        } else if (r.status === "rejected") {
          await db.outbox.update(ev.device_seq, { status: "rejected", reason: r.reason, attempts: ev.attempts + 1 });
          progressed = true;
        } else {
          await db.outbox.update(ev.device_seq, { attempts: ev.attempts + 1, reason: r.reason });
        }
      }
    });
    const rejected = res.results.filter((r) => r.status === "rejected");
    if (rejected.length) toast(`${rejected.length} change(s) rejected by the server — see Sync`, "bad");
    if (!progressed || batch.length < BATCH) return; // only deferred events left: try again next cycle
  }
}

interface PullData {
  server_time: string;
  full: boolean;
  catalog_changed: boolean;
  branch?: Record<string, string>;
  device?: Record<string, string | null>;
  departments?: { id: string; kind: string; name: string }[];
  locations?: import("./db").Location[];
  categories?: import("./db").Category[];
  products?: import("./db").Product[];
  price_list_version?: number;
  users: import("./db").User[];
  role_permissions?: Record<string, Record<string, string | null>>;
  balances: import("./db").Balance[];
  orders: ServerOrder[];
  shifts: ShiftDoc[];
  open_alerts: number;
}
interface ServerOrder {
  id: string; number: string; short_no: number; order_type: string; table_label: string; customer_name: string;
  status: OrderDoc["status"]; opened_by: string; shift_id: string | null; opened_at: string; business_day: string;
  note: string; updated_at: string;
  lines: { id: string; serving_id: string; product_id: string; description: string; qty: string; unit_price: string;
    discount_amount: string; status: "active" | "voided"; is_complimentary: boolean; note: string; added_at: string }[];
  payments: { id: string; method: "cash" | "mpesa" | "card" | "bank"; amount: string; status: OrderDoc["payments"][0]["status"];
    reference: string; tendered: string; change_given: string; occurred_at: string }[];
}

function pendingRefs(events: OutboxEvent[]) {
  const orders = new Set<string>();
  const shifts = new Set<string>();
  for (const e of events) {
    if (typeof e.payload.order_id === "string") orders.add(e.payload.order_id);
    if (typeof e.payload.shift_id === "string") shifts.add(e.payload.shift_id);
  }
  return { orders, shifts };
}

async function pull() {
  const since = await getMeta<string>("lastPull", "");
  const data = await api<PullData>("sync/pull/", { query: { since: since || undefined }, auth: "device", timeoutMs: 30000 });
  const pending = await db.outbox.where("status").equals("pending").toArray();
  const refs = pendingRefs(pending);

  await db.transaction("rw", [db.meta, db.products, db.categories, db.locations, db.users, db.verifiers, db.balances, db.orders, db.shifts], async () => {
    if (data.catalog_changed && data.products) {
      await db.products.clear();
      await db.products.bulkPut(data.products);
      await db.categories.clear();
      await db.categories.bulkPut(data.categories ?? []);
      await db.locations.clear();
      await db.locations.bulkPut(data.locations ?? []);
      await setMeta("branch", data.branch);
      await setMeta("device", data.device);
      await setMeta("departments", data.departments);
      await setMeta("priceListVersion", data.price_list_version ?? 0);
    }
    if (data.role_permissions) await setMeta("rolePermissions", data.role_permissions);
    const localUsers = new Map((await db.users.toArray()).map((u) => [u.id, u]));
    if (data.full) await db.users.clear();
    for (const u of data.users) {
      const before = localUsers.get(u.id);
      await db.users.put(u);
      // A PIN set on THIS device by an admin ("local" stamp) is the PIN the server now has: keep it.
      const setHere = before?.pin_stamp?.startsWith("local");
      // Deactivated, or PIN reset elsewhere: forget the offline PIN check so the old PIN stops working.
      if (!u.is_active || (before && before.pin_stamp !== u.pin_stamp && !setHere)) {
        await db.verifiers.delete(u.id);
        await db.meta.delete(`eventToken:${u.id}`);
        await db.meta.delete(`eventTokenStamp:${u.id}`);
      }
    }
    await db.balances.clear();
    await db.balances.bulkPut(data.balances);

    for (const o of data.orders) {
      if (refs.orders.has(o.id)) continue; // local has newer, unsynced facts for this order
      const local = await db.orders.get(o.id);
      await db.orders.put({
        id: o.id, number: o.number, short_no: o.short_no, order_type: o.order_type, table_label: o.table_label,
        customer_name: o.customer_name, status: o.status, opened_by: o.opened_by, shift_id: o.shift_id,
        opened_at: o.opened_at, business_day: o.business_day, note: o.note, updated_at: o.updated_at,
        bill_printed: local?.bill_printed ?? false,
        lines: o.lines.map((l) => ({
          id: l.id, serving_id: l.serving_id, product_id: l.product_id, description: l.description, qty: Number(l.qty),
          unit_price: toCents(l.unit_price), discount: toCents(l.discount_amount), status: l.status,
          is_complimentary: l.is_complimentary, note: l.note, added_at: l.added_at,
        })),
        payments: o.payments.map((p) => ({
          id: p.id, method: p.method, amount: toCents(p.amount), status: p.status, reference: p.reference,
          tendered: toCents(p.tendered), change_given: toCents(p.change_given), occurred_at: p.occurred_at,
        })),
      });
    }
    // Shifts: server returns open ones. A local open shift missing from the server (and with no pending
    // events) was closed elsewhere (e.g. force-closed by a manager).
    const serverOpen = new Set(data.shifts.map((s) => s.id));
    for (const s of data.shifts) {
      const local = await db.shifts.get(s.id);
      await db.shifts.put({ ...s, movements: local?.movements ?? [] });
    }
    for (const local of await db.shifts.where("status").equals("open").toArray()) {
      if (!serverOpen.has(local.id) && !refs.shifts.has(local.id) && data.full === false) {
        await db.shifts.update(local.id, { status: "closed" });
      }
    }
    await setMeta("lastPull", data.server_time);
  });
  syncState.set({ openAlerts: data.open_alerts });
}

export function startSyncLoop() {
  setEmitListener(() => {
    void refreshCounts();
    scheduleSync(300);
  });
  window.addEventListener("online", () => scheduleSync(100));
  window.addEventListener("offline", () => syncState.set({ hubReachable: false }));
  const loop = async () => {
    await syncNow();
    setTimeout(loop, INTERVAL_MS);
  };
  void loop();
}
