import { db, getMeta, nextCounter, type LineDoc, type OrderDoc, type PaymentDoc, type Product, type Serving } from "./db";
import { emit, type NewEvent } from "./events";
import { uuidv7 } from "./ids";
import { fromCents, toCents } from "./money";
import { buildSnapshot } from "./receipt";
import { session } from "./store";

export interface Totals {
  gross: number;
  discount: number;
  total: number;
  tax: number;
  paid: number;
  pending: number;
  balance: number;
}

export function lineTotal(l: LineDoc): number {
  const gross = Math.round(l.qty * l.unit_price);
  return l.is_complimentary ? 0 : Math.max(gross - l.discount, 0);
}

export function totals(o: OrderDoc, taxRates: Record<string, number> = {}): Totals {
  let gross = 0, total = 0, tax = 0;
  for (const l of o.lines) {
    if (l.status !== "active") continue;
    const lt = lineTotal(l);
    gross += Math.round(l.qty * l.unit_price);
    total += lt;
    const rate = taxRates[l.product_id] ?? 0;
    if (rate) tax += Math.round((lt * rate) / (100 + rate));
  }
  const paid = o.payments.filter((p) => p.status === "confirmed").reduce((s, p) => s + p.amount, 0);
  const pending = o.payments.filter((p) => p.status === "pending" || p.status === "unverified").reduce((s, p) => s + p.amount, 0);
  return { gross, discount: gross - total, total, tax, paid, pending, balance: total - paid };
}

export function statusOf(o: OrderDoc): OrderDoc["status"] {
  if (o.status === "cancelled") return "cancelled";
  const t = totals(o);
  if (t.total > 0 && t.paid >= t.total) return "paid";
  if (t.total > 0 && t.paid + t.pending >= t.total) return "awaiting_verification";
  if (t.paid > 0 || t.pending > 0) return "partially_paid";
  return "open";
}

/** Lines are "committed" once money was taken or a bill printed: changing them then needs approval. */
export const isCommitted = (o: OrderDoc) => o.bill_printed || o.payments.some((p) => p.status !== "failed");

const pad = (n: number, w: number) => String(n).padStart(w, "0");

export function businessDay(cutoff = "06:00", at = new Date()): string {
  const [h, m] = cutoff.split(":").map(Number);
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Nairobi", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(at);
  const value = (type: string) => parts.find((p) => p.type === type)?.value ?? "0";
  const date = new Date(Date.UTC(Number(value("year")), Number(value("month")) - 1, Number(value("day"))));
  if (Number(value("hour")) * 60 + Number(value("minute")) < h * 60 + m) date.setUTCDate(date.getUTCDate() - 1);
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1, 2)}-${pad(date.getUTCDate(), 2)}`;
}

export async function currentBusinessDay(): Promise<string> {
  const branch = await getMeta<Record<string, string> | null>("branch", null);
  return businessDay(branch?.business_day_cutoff ?? "06:00");
}

async function prefix(): Promise<string> {
  const branch = await getMeta<Record<string, string> | null>("branch", null);
  const device = await getMeta<Record<string, string> | null>("device", null);
  return `${branch?.code ?? "XX"}-${device?.code ?? "D0"}`;
}

export async function openShiftFor(userId: string) {
  return (await db.shifts.where("cashier_id").equals(userId).toArray()).find((s) => s.status === "open" || s.status === "returned");
}

export function draftOrder(): OrderDoc {
  const user = session.get().user!;
  return {
    id: uuidv7(), number: "", short_no: 0, order_type: "walk_in", table_label: "", customer_name: "", status: "open",
    opened_by: user.id, shift_id: null, opened_at: new Date().toISOString(), business_day: "", note: "",
    lines: [], payments: [], bill_printed: false, updated_at: new Date().toISOString(),
  };
}

async function save(o: OrderDoc) {
  o.status = statusOf(o);
  o.updated_at = new Date().toISOString();
  await db.orders.put(o);
}

/** Events needed to create the order on the server the first time something is added to it. */
async function openEvents(o: OrderDoc): Promise<NewEvent[]> {
  if (await db.orders.get(o.id)) return [];
  const user = session.get().user!;
  const shift = await openShiftFor(user.id);
  const day = await currentBusinessDay();
  o.number = `${await prefix()}-${pad(await nextCounter("orderSeq"), 6)}`;
  o.short_no = await nextCounter(`short:${day}`);
  o.business_day = shift?.business_day ?? day;
  o.shift_id = shift?.id ?? null;
  return [{
    type: "order.opened",
    payload: { order_id: o.id, number: o.number, short_no: o.short_no, order_type: o.order_type,
      table_label: o.table_label, customer_name: o.customer_name, shift_id: o.shift_id, note: o.note },
  }];
}

export async function addItem(o: OrderDoc, product: Product, serving: Serving, qty = 1, opts: { discount?: number; complimentary?: boolean; approvalId?: string; note?: string; price?: number } = {}): Promise<OrderDoc> {
  const order = structuredClone(o);
  const priceListVersion = await getMeta<number>("priceListVersion", 0);
  const unitPrice = opts.price ?? toCents(serving.price);
  // Same item, uncommitted, no discount/note: bump quantity instead of a new line.
  const existing = order.lines.find((l) => l.serving_id === serving.id && l.status === "active" && !l.discount && !l.is_complimentary && !l.note && l.unit_price === unitPrice);
  if (existing && !isCommitted(order) && !opts.discount && !opts.complimentary && !opts.note) {
    return changeQty(order, existing, existing.qty + qty);
  }
  const line: LineDoc = {
    id: uuidv7(), serving_id: serving.id, product_id: product.id,
    description: product.servings.length > 1 ? `${product.name} · ${serving.name}` : product.name,
    qty, unit_price: unitPrice, discount: opts.discount ?? 0, status: "active",
    is_complimentary: !!opts.complimentary, note: opts.note ?? "", added_at: new Date().toISOString(),
  };
  await emit([], async () => {
    const events = await openEvents(order);
    order.lines.push(line);
    events.push({
      type: "order.line_added",
      payload: {
        order_id: order.id, line_id: line.id, serving_id: serving.id, qty: String(qty), unit_price: fromCents(unitPrice),
        discount_amount: fromCents(line.discount), is_complimentary: line.is_complimentary, note: line.note,
        price_list_version: priceListVersion, approval_id: opts.approvalId,
        // local-only hints (ignored by the server) used to compute pending stock:
        product_id: product.id, base_qty: Number(serving.qty) * qty,
      },
    });
    await emitInTx(events);
    await save(order);
  });
  return order;
}

/** Emit inside an already-open emit() transaction. */
async function emitInTx(events: NewEvent[]) {
  const user = session.get().user!;
  for (const e of events) {
    const actor = e.actorId ?? user.id;
    const actorToken = await getMeta<string>(`eventToken:${actor}`, "");
    if (!actorToken) throw new Error("Sign in online once on this device before recording offline actions");
    const seq = await nextCounter("deviceSeq");
    await db.outbox.add({
      device_seq: seq, event_id: uuidv7(), type: e.type, occurred_at: new Date().toISOString(),
      actor_user_id: actor, actor_token: actorToken, payload: e.payload, status: "pending", attempts: 0,
    });
  }
}

export async function changeQty(o: OrderDoc, line: LineDoc, qty: number, approvalId?: string): Promise<OrderDoc> {
  const order = structuredClone(o);
  const l = order.lines.find((x) => x.id === line.id)!;
  if (qty <= 0) return voidLine(order, l, "Removed before payment", approvalId);
  const product = await db.products.get(l.product_id);
  const serving = product?.servings.find((s) => s.id === l.serving_id);
  const delta = qty - l.qty;
  l.qty = qty;
  await emit([{ type: "order.line_qty_changed", payload: { order_id: order.id, line_id: l.id, qty: String(qty), approval_id: approvalId,
    product_id: l.product_id, base_delta: Number(serving?.qty ?? 1) * delta } }], () => save(order));
  return order;
}

export async function voidLine(o: OrderDoc, line: LineDoc, reason: string, approvalId?: string, wasted = false): Promise<OrderDoc> {
  const order = structuredClone(o);
  const l = order.lines.find((x) => x.id === line.id)!;
  l.status = "voided";
  const product = await db.products.get(l.product_id);
  const serving = product?.servings.find((s) => s.id === l.serving_id);
  await emit([{ type: "order.line_voided", payload: { order_id: order.id, line_id: l.id, reason, approval_id: approvalId, wasted,
    product_id: l.product_id, base_qty: wasted ? 0 : Number(serving?.qty ?? 1) * l.qty } }], () => save(order));
  return order;
}

/** Discounts are applied by re-issuing the line (void + add with discount) so history stays intact. */
export async function discountLine(o: OrderDoc, line: LineDoc, discount: number, approvalId?: string, complimentary = false): Promise<OrderDoc> {
  const product = await db.products.get(line.product_id);
  const serving = product?.servings.find((s) => s.id === line.serving_id);
  if (!product || !serving) throw new Error("Product no longer available");
  let order = await voidLine(o, line, complimentary ? "Re-issued as complimentary" : "Re-issued with discount", approvalId);
  order = await addItem(order, product, serving, line.qty, { discount, complimentary, approvalId, price: line.unit_price, note: line.note || (complimentary ? "Complimentary" : "") });
  return order;
}

export async function updateOrderMeta(o: OrderDoc, patch: Partial<Pick<OrderDoc, "table_label" | "customer_name" | "order_type" | "note">>): Promise<OrderDoc> {
  const order = { ...structuredClone(o), ...patch };
  if (!(await db.orders.get(order.id))) return order; // still a draft: sent with order.opened
  await emit([{ type: "order.updated", payload: { order_id: order.id, ...patch } }], () => save(order));
  return order;
}

export async function addPayment(o: OrderDoc, p: Omit<PaymentDoc, "id" | "occurred_at">): Promise<OrderDoc> {
  const order = structuredClone(o);
  const user = session.get().user!;
  const shift = await openShiftFor(user.id);
  if (p.method === "cash" && !shift) throw new Error("Open your cash shift before taking a cash payment");
  const payment: PaymentDoc = { ...p, id: uuidv7(), occurred_at: new Date().toISOString() };
  order.payments.push(payment);
  await emit([{ type: "order.payment_added", payload: {
    order_id: order.id, payment_id: payment.id, method: p.method, amount: fromCents(p.amount), tendered: fromCents(p.tendered),
    change_given: fromCents(p.change_given), reference: p.reference, shift_id: shift?.id ?? null,
  } }], async () => {
    await save(order);
    if (shift && p.method === "cash") {
      const s = await db.shifts.get(shift.id);
      if (s) await db.shifts.put({ ...s, movements: [...(s.movements ?? []), { id: payment.id, kind: "cash_sale", amount: p.amount, note: order.number }] });
    }
  });
  return order;
}

export async function cancelOrder(o: OrderDoc, reason: string, approvalId?: string): Promise<OrderDoc> {
  const order = structuredClone(o);
  if (!(await db.orders.get(order.id))) return order;
  order.lines.forEach((l) => (l.status = "voided"));
  order.status = "cancelled";
  await emit([{ type: "order.cancelled", payload: { order_id: order.id, reason, approval_id: approvalId } }], async () => {
    order.updated_at = new Date().toISOString();
    await db.orders.put(order);
  });
  return order;
}

/** Issue a receipt (or interim bill). Returns the snapshot to print. */
export async function issueReceipt(o: OrderDoc, kind: "sale" | "interim_bill") {
  const order = structuredClone(o);
  const id = uuidv7();
  let snapshot!: Awaited<ReturnType<typeof buildSnapshot>>;
  await emit([], async () => {
    const n = await nextCounter(`receipts:${order.id}`);
    const number = `${order.number}-${kind === "sale" ? "R" : "B"}${n}`;
    snapshot = await buildSnapshot(order, number, kind);
    await emitInTx([{ type: "receipt.issued", payload: { order_id: order.id, receipt_id: id, number, kind, snapshot } }]);
    await db.receipts.put({ id, order_id: order.id, number, issued_at: snapshot.issued_at, snapshot });
    if (kind === "interim_bill") {
      order.bill_printed = true;
      await save(order);
    }
  });
  return { snapshot, order };
}

export async function approvalEvent(approvalId: string, permission: string, approverId: string, reason: string,
  subject: { type: string; id: string }): Promise<string> {
  await emit([{ type: "approval.granted", payload: { approval_id: approvalId, permission_code: permission, approved_by: approverId,
    reason, subject_type: subject.type, subject_id: subject.id } }]);
  return approvalId;
}
