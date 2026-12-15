import { db, getMeta, type OrderDoc, type ReceiptSnapshot } from "./db";
import { amt, fromCents, qtyStr } from "./money";
import { lineTotal, totals } from "./orders";
import { session, syncState } from "./store";

export async function buildSnapshot(o: OrderDoc, number: string, kind: ReceiptSnapshot["kind"]): Promise<ReceiptSnapshot> {
  const branch = (await getMeta<Record<string, string> | null>("branch", null)) ?? {};
  const rates: Record<string, number> = {};
  for (const l of o.lines) {
    const p = await db.products.get(l.product_id);
    rates[l.product_id] = Number(p?.tax_rate ?? 0);
  }
  const t = totals(o, rates);
  const user = session.get().user;
  return {
    business: branch.organization ?? "Taifa", branch: branch.name ?? "", address: branch.address ?? "", phone: branch.phone ?? "",
    kra_pin: branch.kra_pin ?? "", receipt_number: number, order_number: o.number, short_no: o.short_no, table: o.table_label,
    order_type: o.order_type, cashier: user?.name ?? "", issued_at: new Date().toISOString(),
    lines: o.lines.filter((l) => l.status === "active").map((l) => ({
      description: l.description + (l.is_complimentary ? " (COMP)" : ""), qty: qtyStr(l.qty), unit_price: fromCents(l.unit_price),
      discount: fromCents(l.is_complimentary ? Math.round(l.qty * l.unit_price) : l.discount), total: fromCents(lineTotal(l)),
    })),
    subtotal: fromCents(t.gross), discount: fromCents(t.discount), tax: fromCents(t.tax), total: fromCents(t.total),
    payments: o.payments.filter((p) => p.status !== "failed").map((p) => ({
      method: p.method, amount: fromCents(p.amount), tendered: fromCents(p.tendered), change: fromCents(p.change_given),
      reference: p.reference, status: p.status,
    })),
    paid: fromCents(t.paid), pending: fromCents(t.pending), balance: fromCents(t.balance), footer: branch.receipt_footer ?? "",
    offline: !syncState.get().hubReachable, kind,
  };
}

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const METHOD: Record<string, string> = { cash: "Cash", mpesa: "M-Pesa", card: "Card", bank: "Bank" };

export function receiptDocumentName(s: ReceiptSnapshot): string {
  const timestamp = new Date(s.issued_at).toISOString().replace(/[:.]/g, "-");
  return `Taifa-${s.kind}-${s.receipt_number}-${timestamp}`;
}

/** Receipt HTML for 58/80 mm thermal paper or A4. No limit on the number of lines. */
export function receiptHtml(s: ReceiptSnapshot, width: "58mm" | "80mm" | "A4" = "80mm"): string {
  const n = (v: string) => amt(Math.round(Number(v) * 100));
  const title = s.kind === "interim_bill" ? "BILL — NOT A RECEIPT" : s.kind === "reprint" ? "RECEIPT (REPRINT)" : "RECEIPT";
  const documentName = receiptDocumentName(s);
  const rows = s.lines.map((l) => `<tr><td colspan="3">${esc(l.description)}</td></tr>
    <tr class="sub"><td>${esc(l.qty)} × ${n(l.unit_price)}</td><td>${Number(l.discount) ? "−" + n(l.discount) : ""}</td><td class="r">${n(l.total)}</td></tr>`).join("");
  const pays = s.payments.map((p) => `<tr><td colspan="2">${METHOD[p.method] ?? p.method}${p.reference ? " " + esc(p.reference) : ""}${
    p.status !== "confirmed" ? " (unverified)" : ""}</td><td class="r">${n(p.method === "cash" ? p.tendered : p.amount)}</td></tr>`).join("");
  const change = s.payments.reduce((a, p) => a + Number(p.change), 0);
  const page = width === "A4" ? "A4" : `${width} auto`;
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(documentName)}</title><style>
  @page { size: ${page}; margin: ${width === "A4" ? "15mm" : "2mm"}; }
  body { font: ${width === "58mm" ? "11px" : "12px"}/1.35 ui-monospace, Menlo, Consolas, monospace; color: #000; margin: 0;
         width: ${width === "A4" ? "auto" : width === "58mm" ? "54mm" : "76mm"}; }
  h1 { font-size: 1.25em; margin: 0; text-align: center; } .c { text-align: center; } .r { text-align: right; white-space: nowrap; }
  table { width: 100%; border-collapse: collapse; } td { vertical-align: top; padding: 0; } tr.sub td { padding-bottom: 2px; }
  hr { border: 0; border-top: 1px dashed #000; margin: 4px 0; } .big td { font-weight: 700; font-size: 1.15em; }
  thead { display: table-header-group; }
  </style></head><body>
  <h1>${esc(s.business)}</h1><div class="c">${esc(s.branch)}${s.address ? "<br>" + esc(s.address) : ""}${s.phone ? "<br>Tel " + esc(s.phone) : ""}${s.kra_pin ? "<br>PIN " + esc(s.kra_pin) : ""}</div>
  <hr><div class="c"><b>${title}</b></div>
  <table><tr><td>No.</td><td class="r">${esc(s.receipt_number)}</td></tr>
  <tr><td>Order</td><td class="r">#${s.short_no} ${s.table ? "· Table " + esc(s.table) : ""}</td></tr>
  <tr><td>Date</td><td class="r">${new Date(s.issued_at).toLocaleString("en-KE")}</td></tr>
  <tr><td>Served by</td><td class="r">${esc(s.cashier)}</td></tr></table><hr>
  <table>${rows}</table><hr>
  <table><tr><td colspan="2">Subtotal</td><td class="r">${n(s.subtotal)}</td></tr>
  ${Number(s.discount) ? `<tr><td colspan="2">Discount</td><td class="r">−${n(s.discount)}</td></tr>` : ""}
  <tr><td colspan="2">VAT (incl.)</td><td class="r">${n(s.tax)}</td></tr>
  <tr class="big"><td colspan="2">TOTAL KSh</td><td class="r">${n(s.total)}</td></tr></table><hr>
  <table>${pays}
  ${change ? `<tr><td colspan="2">Change</td><td class="r">${amt(Math.round(change * 100))}</td></tr>` : ""}
  ${Number(s.pending) ? `<tr><td colspan="2">Awaiting verification</td><td class="r">${n(s.pending)}</td></tr>` : ""}
  <tr><td colspan="2"><b>Balance due</b></td><td class="r"><b>${n(s.balance)}</b></td></tr></table><hr>
  <div class="c">${esc(s.footer)}</div>
  ${s.offline ? '<div class="c">Offline ref — fiscal receipt pending</div>' : ""}
  </body></html>`;
}

/** Print via a hidden iframe (works with OS-installed USB/Bluetooth/network thermal printers). */
export function printHtml(html: string, documentName?: string) {
  const frame = document.createElement("iframe");
  frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
  document.body.appendChild(frame);
  const doc = frame.contentDocument!;
  doc.open();
  doc.write(html);
  doc.close();
  setTimeout(() => {
    const previousTitle = document.title;
    if (documentName) document.title = documentName;
    const restoreTitle = () => {
      document.title = previousTitle;
      window.removeEventListener("afterprint", restoreTitle);
      frame.contentWindow?.removeEventListener("afterprint", restoreTitle);
    };
    window.addEventListener("afterprint", restoreTitle, { once: true });
    frame.contentWindow?.addEventListener("afterprint", restoreTitle, { once: true });
    frame.contentWindow?.focus();
    frame.contentWindow?.print();
    setTimeout(() => { restoreTitle(); frame.remove(); }, 60000);
  }, 150);
}

export async function printReceipt(s: ReceiptSnapshot) {
  const width = await getMeta<"58mm" | "80mm" | "A4">("paperWidth", "80mm");
  printHtml(receiptHtml(s, width), receiptDocumentName(s));
}
