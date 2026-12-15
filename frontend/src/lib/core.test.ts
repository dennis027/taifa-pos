import "fake-indexeddb/auto";
import { beforeEach, describe, expect, it } from "vitest";
import { db, setMeta, type Product, type ReceiptSnapshot } from "./db";
import { uuidv7 } from "./ids";
import { addItem, addPayment, businessDay, changeQty, draftOrder, statusOf, totals, voidLine } from "./orders";
import { receiptDocumentName, receiptHtml } from "./receipt";
import { describeQty, stockViews } from "./stock";
import { session } from "./store";

const tusker: Product = {
  id: "p-tusker", sku: "T", name: "Tusker", category_id: "c", kind: "stock_item", base_unit: "btl", tax_rate: "16", is_active: true,
  min_stock: "0", image: null, sale_location_id: "loc-bar", allow_negative: true, recipe: null,
  packagings: [{ id: 1, unit: "crate", qty: "24", barcode: "", is_purchase_unit: true, is_count_unit: true }],
  servings: [{ id: "s-tusker", name: "Bottle", qty: "1", barcode: "6161", is_default: true, price: "350.00", is_active: true }],
};
const gin: Product = {
  ...tusker, id: "p-gin", name: "Gin", base_unit: "ml",
  packagings: [{ id: 2, unit: "btl", qty: "750", barcode: "", is_purchase_unit: true, is_count_unit: true }],
  servings: [{ id: "s-gin", name: "Single", qty: "30", barcode: "", is_default: true, price: "150.00", is_active: true }],
};

beforeEach(async () => {
  await db.delete();
  await db.open();
  await db.products.bulkPut([tusker, gin]);
  await db.balances.put({ location_id: "loc-bar", product_id: "p-tusker", qty: "312" });
  await setMeta("branch", { code: "TA", business_day_cutoff: "06:00" });
  await setMeta("device", { code: "P01", default_location_id: "loc-bar" });
  await setMeta("eventToken:u1", "test-proof");
  session.set({ user: { id: "u1", username: "jane", name: "Jane", is_active: true, has_pin: true, permissions: { "pos.access": null } } });
});

describe("ids", () => {
  it("uuidv7 is valid and time-ordered", () => {
    const a = uuidv7();
    const b = uuidv7();
    expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(a.slice(0, 13) <= b.slice(0, 13)).toBe(true);
  });
});

describe("stock maths", () => {
  it("shows crates and bottles", () => {
    expect(describeQty(tusker, 312)).toBe("13 crates");
    expect(describeQty(tusker, 308)).toBe("12 crates + 20 bottles");
    expect(describeQty(gin, 4830)).toBe("6 bottles + 330 ml");
  });
  it("business day follows the cut-off", () => {
    expect(businessDay("06:00", new Date("2026-12-05T00:30:00Z"))).toBe("2026-12-04"); // 03:30 in Nairobi
    expect(businessDay("06:00", new Date("2026-12-05T03:30:00Z"))).toBe("2026-12-05"); // 06:30 in Nairobi
  });
});

describe("receipt print names", () => {
  it("includes a timestamp so print/PDF names are unique", () => {
    const snapshot = {
      business: "Taifa", branch: "Club A", address: "", phone: "", kra_pin: "", receipt_number: "TA-P01-000001-R1",
      order_number: "TA-P01-000001", short_no: 1, table: "", order_type: "walk_in", cashier: "Jane",
      issued_at: "2026-12-15T10:30:45.123Z", lines: [], subtotal: "0", discount: "0", tax: "0", total: "0",
      payments: [], paid: "0", pending: "0", balance: "0", footer: "", offline: false, kind: "sale",
    } as ReceiptSnapshot;
    const html = receiptHtml(snapshot);
    const expected = "Taifa-sale-TA-P01-000001-R1-2026-12-15T10-30-45-123Z";
    expect(html).toContain(`<title>${expected}</title>`);
    expect(receiptDocumentName(snapshot)).toBe(expected);
  });
});

describe("offline order flow", () => {
  it("records events in the outbox and keeps totals, status and pending stock honest", async () => {
    let o = draftOrder();
    o = await addItem(o, tusker, tusker.servings[0], 2);
    o = await addItem(o, tusker, tusker.servings[0], 1); // merges into the same line while uncommitted
    o = await addItem(o, gin, gin.servings[0], 2);
    expect(o.lines.filter((l) => l.status === "active")).toHaveLength(2);
    expect(totals(o).total).toBe(3 * 35000 + 2 * 15000);

    const types = (await db.outbox.orderBy("device_seq").toArray()).map((e) => e.type);
    expect(types).toEqual(["order.opened", "order.line_added", "order.line_qty_changed", "order.line_added"]);
    const seqs = (await db.outbox.toArray()).map((e) => e.device_seq);
    expect(seqs).toEqual([1, 2, 3, 4]); // gap-free per-device sequence

    const views = await stockViews();
    const t = views.get("loc-bar|p-tusker")!;
    expect(t.confirmed).toBe(312);
    expect(t.pending).toBe(-3);
    expect(t.available).toBe(309);

    o = await voidLine(o, o.lines[1], "mistake");
    expect((await stockViews()).get("loc-bar|p-gin")!.pending).toBe(0);

    // Unverified M-Pesa never counts as paid.
    await db.shifts.put({ id: "shift-1", number: "TA-P01-S1", cashier_id: "u1", status: "open",
      opened_at: new Date().toISOString(), opening_float: "0", business_day: "2026-12-05", movements: [] });
    o = await addPayment(o, { method: "cash", amount: 50000, tendered: 50000, change_given: 0, status: "confirmed", reference: "" });
    o = await addPayment(o, { method: "mpesa", amount: 55000, tendered: 55000, change_given: 0, status: "unverified", reference: "RKL7X2ABCD" });
    expect(totals(o).paid).toBe(50000);
    expect(statusOf(o)).toBe("awaiting_verification");
    expect(o.number).toMatch(/^TA-P01-000001$/);
  });

  it("quantity change emits a delta for stock", async () => {
    let o = await addItem(draftOrder(), tusker, tusker.servings[0], 5);
    o = await changeQty(o, o.lines[0], 2);
    const views = await stockViews();
    expect(views.get("loc-bar|p-tusker")!.pending).toBe(-2);
  });
});
