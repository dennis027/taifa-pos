import Dexie, { type Table } from "dexie";

export interface Serving {
  id: string;
  name: string;
  qty: string; // base units per serving
  barcode: string;
  is_default: boolean;
  price: string | null;
  is_active: boolean;
}
export interface Packaging {
  id: number;
  unit: string;
  qty: string;
  barcode: string;
  is_purchase_unit: boolean;
  is_count_unit: boolean;
}
export interface Product {
  id: string;
  sku: string;
  name: string;
  category_id: string;
  kind: "stock_item" | "menu_item" | "ingredient" | "service";
  base_unit: string;
  tax_rate: string;
  is_active: boolean;
  min_stock: string;
  image: string | null;
  sale_location_id: string | null;
  allow_negative: boolean;
  recipe: { version_id: string; version_no: number; ingredients: { product_id: string; qty: string }[] } | null;
  packagings: Packaging[];
  servings: Serving[];
}
export interface Category {
  id: string;
  name: string;
  parent_id: string | null;
  department_kind: string;
  sort: number;
}
export interface Location {
  id: string;
  name: string;
  kind: string;
  department_id: string;
  allows_sales: boolean;
}
export interface User {
  id: string;
  username: string;
  name: string;
  is_active: boolean;
  has_pin: boolean;
  pin_stamp?: string;
  permissions: Record<string, string | null>;
}
export interface Verifier {
  userId: string;
  salt: string;
  hash: string;
  iterations: number;
  savedAt: number;
}
export interface Balance {
  location_id: string;
  product_id: string;
  qty: string;
}
export interface LineDoc {
  id: string;
  serving_id: string;
  product_id: string;
  description: string;
  qty: number;
  unit_price: number; // cents
  discount: number; // cents
  status: "active" | "voided";
  is_complimentary: boolean;
  note: string;
  added_at: string;
}
export interface PaymentDoc {
  id: string;
  method: "cash" | "mpesa" | "card" | "bank";
  amount: number; // cents applied
  tendered: number;
  change_given: number;
  status: "confirmed" | "pending" | "unverified" | "failed" | "reversed";
  reference: string;
  occurred_at: string;
}
export type OrderStatus = "open" | "partially_paid" | "awaiting_verification" | "paid" | "cancelled";
export interface OrderDoc {
  id: string;
  number: string;
  short_no: number;
  order_type: string;
  table_label: string;
  customer_name: string;
  status: OrderStatus;
  opened_by: string;
  shift_id: string | null;
  opened_at: string;
  business_day: string;
  note: string;
  lines: LineDoc[];
  payments: PaymentDoc[];
  bill_printed: boolean;
  updated_at: string;
}
export interface ShiftDoc {
  id: string;
  number: string;
  cashier_id: string;
  status: string;
  opened_at: string;
  opening_float: string;
  business_day: string;
  /** Local-only cash movements recorded on this device (expenses, drops). */
  movements?: { id: string; kind: string; amount: number; note: string }[];
}
export interface OutboxEvent {
  device_seq: number;
  event_id: string;
  type: string;
  occurred_at: string;
  actor_user_id: string;
  actor_token: string;
  payload: Record<string, unknown>;
  status: "pending" | "rejected";
  reason?: string;
  attempts: number;
}
export interface ReceiptDoc {
  id: string;
  order_id: string;
  number: string;
  issued_at: string;
  snapshot: ReceiptSnapshot;
}
export interface ReceiptSnapshot {
  business: string;
  branch: string;
  address: string;
  phone: string;
  kra_pin: string;
  receipt_number: string;
  order_number: string;
  short_no: number;
  table: string;
  order_type: string;
  cashier: string;
  issued_at: string;
  lines: { description: string; qty: string; unit_price: string; discount: string; total: string }[];
  subtotal: string;
  discount: string;
  tax: string;
  total: string;
  payments: { method: string; amount: string; tendered: string; change: string; reference: string; status: string }[];
  paid: string;
  pending: string;
  balance: string;
  footer: string;
  offline: boolean;
  kind: "sale" | "interim_bill" | "reprint";
}
export interface Meta {
  key: string;
  value: unknown;
}

class TaifaDB extends Dexie {
  meta!: Table<Meta, string>;
  products!: Table<Product, string>;
  categories!: Table<Category, string>;
  locations!: Table<Location, string>;
  users!: Table<User, string>;
  verifiers!: Table<Verifier, string>;
  balances!: Table<Balance, [string, string]>;
  orders!: Table<OrderDoc, string>;
  shifts!: Table<ShiftDoc, string>;
  outbox!: Table<OutboxEvent, number>;
  receipts!: Table<ReceiptDoc, string>;

  constructor() {
    super("taifa-pos");
    this.version(1).stores({
      meta: "&key",
      products: "&id, sku, category_id, name",
      categories: "&id",
      locations: "&id",
      users: "&id",
      verifiers: "&userId",
      balances: "&[location_id+product_id], product_id",
      orders: "&id, status, shift_id, business_day",
      shifts: "&id, cashier_id, status",
      outbox: "&device_seq, &event_id, status",
      receipts: "&id, order_id",
    });
  }
}

export const db = new TaifaDB();

export async function getMeta<T>(key: string, fallback: T): Promise<T> {
  const row = await db.meta.get(key);
  return row === undefined ? fallback : (row.value as T);
}
export async function setMeta(key: string, value: unknown): Promise<void> {
  await db.meta.put({ key, value });
}

/** Increment a named counter inside the current transaction (caller wraps in db.transaction). */
export async function nextCounter(key: string): Promise<number> {
  const current = await getMeta<number>(key, 0);
  const next = current + 1;
  await setMeta(key, next);
  return next;
}
