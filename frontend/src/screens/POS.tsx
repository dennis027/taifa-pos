import { useLiveQuery } from "dexie-react-hooks";
import { ChevronDown, ChevronUp, CreditCard, Gift, Lock, Minus, PackageSearch, Percent, Plus, Printer, Search, ShoppingBasket, Trash2, UserRound, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { AreaSwitch, Empty } from "../components/layout";
import { Confirm, Modal, Prompt, requestApproval } from "../components/ui";
import { db, getMeta, setMeta, type LineDoc, type OrderDoc, type Product, type Serving } from "../lib/db";
import { amt, ksh, qtyStr } from "../lib/money";
import {
  addItem, cancelOrder, changeQty, discountLine, draftOrder, isCommitted, issueReceipt, lineTotal, openShiftFor, totals,
  updateOrderMeta, voidLine,
} from "../lib/orders";
import { printReceipt } from "../lib/receipt";
import { defaultLocationId, servingsAvailable, stockViews } from "../lib/stock";
import { can, limitOf, session, toast } from "../lib/store";
import PayDialog from "./PayDialog";

const ORDER_TYPES: [string, string][] = [["walk_in", "Walk-in"], ["table", "Table"], ["takeaway", "Takeaway"]];

/** Run `fn` with the user's own permission, or after a manager approval. Returns false if refused. */
async function authorize(perm: string, action: string, subject: { type: string; id: string }): Promise<{ ok: boolean; approvalId?: string }> {
  if (can(perm)) return { ok: true };
  const approvalId = await requestApproval(perm, action, subject);
  return approvalId ? { ok: true, approvalId } : { ok: false };
}

export default function POS({ resumeId, onResumed }: { resumeId: string | null; onResumed: () => void }) {
  const user = session.use((s) => s.user)!;
  const products = useLiveQuery(() => db.products.toArray(), []) ?? [];
  const categories = useLiveQuery(() => db.categories.toArray(), []) ?? [];
  const outboxSize = useLiveQuery(() => db.outbox.count(), []);
  const balancesStamp = useLiveQuery(() => db.balances.count(), []);
  const views = useLiveQuery(() => stockViews(), [outboxSize, balancesStamp]);
  const defLoc = useLiveQuery(() => defaultLocationId(), []);
  const shift = useLiveQuery(() => openShiftFor(user.id), [user.id, outboxSize]);

  const [order, setOrder] = useState<OrderDoc>(() => draftOrder());
  const [cat, setCat] = useState<string>("all");
  const [areaPick, setAreaPick] = useState<string | null>(null);
  const defLocKind = useLiveQuery(async () => (defLoc ? (await db.locations.get(defLoc))?.kind : undefined), [defLoc]);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const [picker, setPicker] = useState<Product | null>(null);
  const [paying, setPaying] = useState(false);
  // Phones only: the order is a bar under the products until it is opened (see .pos.cart-open in styles.css).
  const [cartOpen, setCartOpen] = useState(false);
  const [dialog, setDialog] = useState<null | "discount" | "void" | "cancel" | "table" | "customer">(null);
  const busy = useRef(false);

  // Restore the order this user was working on (survives lock screen and reloads).
  useEffect(() => {
    (async () => {
      const id = resumeId ?? (await getMeta<string>(`currentOrder:${user.id}`, ""));
      const found = id ? await db.orders.get(id) : undefined;
      if (found && found.status !== "paid" && found.status !== "cancelled") setOrder(found);
      if (resumeId) onResumed();
    })();
  }, [resumeId, user.id, onResumed]);
  useEffect(() => { void setMeta(`currentOrder:${user.id}`, order.id); }, [order.id, user.id]);

  // Pick up changes to this order made elsewhere (other devices via the hub, M-Pesa confirmations).
  const stored = useLiveQuery(() => db.orders.get(order.id), [order.id]);
  useEffect(() => {
    if (stored && stored.updated_at > order.updated_at) setOrder(stored);
  }, [stored, order.updated_at]);

  const rates = useMemo(() => Object.fromEntries(products.map((p) => [p.id, Number(p.tax_rate)])), [products]);
  const t = totals(order, rates);
  const committed = isCommitted(order);
  const sellable = products.filter((p) => p.is_active && p.kind !== "ingredient" && p.servings.some((s) => s.is_active && s.price));
  const area = areaPick ?? (defLocKind === "kitchen" ? "restaurant" : "bar");
  const catKind = useMemo(() => new Map(categories.map((c) => [c.id, c.department_kind === "restaurant" ? "restaurant" : "bar"])), [categories]);
  const areaOf = (p: Product) => catKind.get(p.category_id ?? "") ?? "bar";
  const shown = sellable.filter((p) => {
    if (q) {
      const needle = q.toLowerCase();
      return p.name.toLowerCase().includes(needle) || p.sku.toLowerCase().includes(needle) || p.servings.some((s) => s.barcode === q);
    }
    return areaOf(p) === area && (cat === "all" || p.category_id === cat);
  });
  const usedCats = categories.filter((c) => catKind.get(c.id) === area && sellable.some((p) => p.category_id === c.id)).sort((a, b) => a.sort - b.sort);

  const run = async (fn: () => Promise<void>) => {
    if (busy.current) return;
    busy.current = true;
    try { await fn(); } catch (e) { toast((e as Error).message, "bad"); } finally { busy.current = false; }
  };

  const add = (p: Product, s: Serving, qty = 1) => run(async () => {
    const avail = views && defLoc !== undefined ? servingsAvailable(p, views, defLoc) : null;
    if (avail !== null && avail < qty) {
      if (!p.allow_negative) {
        const a = await authorize("sales.sell_unavailable", `Sell ${p.name} — stock shows ${Math.max(avail, 0)}`, { type: "order", id: order.id });
        if (!a.ok) return;
      } else {
        toast(`${p.name}: stock shows ${Math.max(avail, 0)} on this device — selling anyway`, "warn");
      }
    }
    const next = await addItem(order, p, s, qty);
    setOrder(next);
    setSel(next.lines[next.lines.length - 1]?.id ?? null);
  });

  const tap = (p: Product) => {
    const active = p.servings.filter((s) => s.is_active && s.price);
    if (active.length > 1) setPicker(p);
    else if (active[0]) void add(p, active[0]);
  };

  // Barcode scanners type fast and end with Enter.
  useEffect(() => {
    let buf = "", last = 0;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      const now = Date.now();
      if (now - last > 80) buf = "";
      last = now;
      if (e.key === "Enter" && buf.length >= 4) { scan(buf); buf = ""; }
      else if (e.key.length === 1) buf += e.key;
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const scan = (code: string) => {
    for (const p of sellable) {
      const s = p.servings.find((x) => x.barcode === code);
      if (s) return void add(p, s);
      const pk = p.packagings.find((x) => x.barcode === code);
      if (pk) {
        const s2 = p.servings.find((x) => x.qty === pk.qty) ?? p.servings.find((x) => x.is_default) ?? p.servings[0];
        return void add(p, s2);
      }
    }
    toast(`No product with barcode ${code}`, "warn");
  };

  const selLine = order.lines.find((l) => l.id === sel && l.status === "active");

  const setQty = (l: LineDoc, qty: number) => run(async () => {
    let approvalId: string | undefined;
    if (qty < l.qty && committed) {
      const a = await authorize("sales.void_line", `Reduce ${l.description} from ${qtyStr(l.qty)} to ${qtyStr(qty)}`, { type: "order", id: order.id });
      if (!a.ok) return;
      approvalId = a.approvalId;
    }
    setOrder(await changeQty(order, l, qty, approvalId));
  });

  const newOrder = () => { setOrder(draftOrder()); setSel(null); setQ(""); setCartOpen(false); };
  const itemCount = order.lines.filter((l) => l.status === "active").reduce((n, l) => n + Number(l.qty), 0);
  const afterPayment = async (o: OrderDoc) => {
    setPaying(false);
    setOrder(o);
    if (o.status === "paid" || o.status === "awaiting_verification") {
      const { snapshot } = await issueReceipt(o, "sale");
      if (await getMeta<boolean>("autoPrint", true)) await printReceipt(snapshot);
      toast(o.status === "paid" ? `Paid · change ${ksh(o.payments.reduce((s, p) => s + p.change_given, 0))}` : "Receipt issued — M-Pesa awaiting verification", o.status === "paid" ? "ok" : "warn");
      newOrder();
    }
  };

  return (
    <div className={`pos${cartOpen ? " cart-open" : ""}`}>
      <section className="catalog">
        <div className="pos-top">
          <AreaSwitch value={area} onChange={(a) => { setAreaPick(a); setCat("all"); setQ(""); }}
            areas={[{ id: "bar", name: "Bar", kind: "bar" }, { id: "restaurant", name: "Restaurant", kind: "restaurant" }]} />
          <div className="search">
            <input placeholder="Search products or scan a barcode…" value={q} onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && q) { const exact = shown.length === 1 ? shown[0] : null; if (exact) { tap(exact); setQ(""); } else scan(q); } }} />
            {q ? <button className="ghost icon" style={{ position: "absolute", right: 2, top: 2, minHeight: 42 }} onClick={() => setQ("")} aria-label="Clear search"><X size={18} /></button>
              : <Search size={18} />}
          </div>
        </div>
        <div className="cats">
          <button className={cat === "all" ? "on" : ""} onClick={() => setCat("all")}>All</button>
          {usedCats.map((c) => <button key={c.id} className={cat === c.id ? "on" : ""} onClick={() => { setCat(c.id); setQ(""); }}>{c.name}</button>)}
        </div>
        <div className="tiles">
          {shown.map((p) => {
            const avail = views && defLoc !== undefined ? servingsAvailable(p, views, defLoc) : null;
            const def = p.servings.find((s) => s.is_default) ?? p.servings[0];
            const low = avail !== null && avail <= Math.max(Number(p.min_stock) / Number(def.qty), 0);
            return (
              <button key={p.id} className={`tile${avail !== null && avail <= 0 ? " out" : ""}`} onClick={() => tap(p)}>
                <span className="nm">{p.name}</span>
                <span className="sz">{p.servings.length > 1 ? `${p.servings.length} sizes` : def.name}</span>
                <span className="pr">{ksh(Math.round(Number(def.price) * 100))}</span>
                {avail !== null && (
                  <span className={`st badge ${avail <= 0 ? "bad" : low ? "warn" : "ok"}`} title="Left in stock">
                    {avail <= 0 ? "Out of stock" : `≈ ${avail} left`}
                  </span>
                )}
              </button>
            );
          })}
          {!shown.length && <Empty icon={PackageSearch}>No products match “{q}”.</Empty>}
        </div>
      </section>

      <aside className="cart">
        <button className="cart-peek" onClick={() => setCartOpen(!cartOpen)} aria-expanded={cartOpen}>
          <ShoppingBasket size={19} />
          <span className="grow" style={{ textAlign: "left" }}>
            {cartOpen ? "Back to products" : itemCount ? `${qtyStr(itemCount)} item${itemCount === 1 ? "" : "s"} · ${ksh(t.total)}` : "Order is empty"}
          </span>
          <span className="muted small">{cartOpen ? "" : "View order"}</span>
          {cartOpen ? <ChevronDown size={18} /> : <ChevronUp size={18} />}
        </button>
        <div className="cart-head">
          <div className="row">
            <div className="grow">
              <div style={{ fontWeight: 700, fontSize: "1.05em" }}>{order.number ? `Order #${order.short_no}` : "New order"}</div>
              <div className="muted small">{order.number || "Tap products to start"}</div>
            </div>
            <button onClick={newOrder} title="Park this order and start a new one"><Plus size={17} />{order.lines.length ? "Hold / New" : "New"}</button>
          </div>
          <div className="seg">
            {ORDER_TYPES.map(([v, label]) => (
              <button key={v} className={order.order_type === v ? "on" : ""} style={{ minHeight: 36, padding: "0 12px" }} onClick={() => run(async () => {
                setOrder(await updateOrderMeta(order, { order_type: v }));
                if (v === "table") setDialog("table");
              })}>{v === "table" && order.table_label ? `Table ${order.table_label}` : label}</button>
            ))}
            <button style={{ minHeight: 36, padding: "0 12px" }} onClick={() => setDialog("customer")}><UserRound size={16} />{order.customer_name || "Name"}</button>
          </div>
        </div>

        <div className="lines">
          {!order.lines.length && <Empty icon={ShoppingBasket}>The order is empty.<br />Tap a product to add it.</Empty>}
          {order.lines.map((l) => (
            <div key={l.id} className={`line${l.status === "voided" ? " void" : ""}${sel === l.id ? " sel" : ""}`}
              onClick={() => l.status === "active" && setSel(sel === l.id ? null : l.id)}>
              <span className="qty">{qtyStr(l.qty)}</span>
              <div style={{ fontWeight: 600 }}>{l.description}{l.is_complimentary && <span className="badge info" style={{ marginLeft: 6 }}>COMP</span>}</div>
              <div className="num" style={{ fontWeight: 600 }}>{amt(lineTotal(l))}</div>
              <div className="muted small">@ {amt(l.unit_price)}{l.discount && !l.is_complimentary ? ` · −${amt(l.discount)}` : ""}{l.note ? ` · ${l.note}` : ""}</div>
              {sel === l.id && l.status === "active" && (
                <div className="line-tools" onClick={(e) => e.stopPropagation()}>
                  <button onClick={() => setQty(l, l.qty - 1)} aria-label="Decrease"><Minus size={16} /></button>
                  <button onClick={() => setQty(l, l.qty + 1)} aria-label="Increase"><Plus size={16} /></button>
                  <button onClick={() => setDialog("discount")} disabled={committed}><Percent size={15} />Discount</button>
                  <button onClick={() => run(async () => {
                    const a = await authorize("sales.complimentary", `Complimentary ${l.description}`, { type: "order", id: order.id });
                    if (a.ok) setOrder(await discountLine(order, l, 0, a.approvalId, true));
                  })} disabled={committed}><Gift size={15} />Comp</button>
                  <button className="danger" onClick={() => setDialog("void")}>{committed ? <><Lock size={15} />Void</> : <><Trash2 size={15} />Remove</>}</button>
                </div>
              )}
            </div>
          ))}
        </div>

        <div className="cart-foot">
          <div className="sum">
            {t.discount > 0 && <><span className="muted">Discounts</span><span>−{amt(t.discount)}</span></>}
            <span className="muted">VAT (incl.)</span><span>{amt(t.tax)}</span>
            {t.paid > 0 && <><span className="muted">Paid</span><span className="ok">{amt(t.paid)}</span></>}
            {t.pending > 0 && <><span className="muted">Awaiting M-Pesa verification</span><span className="warn">{amt(t.pending)}</span></>}
            <span className="total">{t.paid || t.pending ? "Balance" : "Total"}</span>
            <span className="total">{ksh(t.paid || t.pending ? t.total - t.paid - t.pending : t.total)}</span>
          </div>
          <div className="row">
            <button className="grow" disabled={!order.lines.length} onClick={() => run(async () => {
              const { snapshot, order: o } = await issueReceipt(order, "interim_bill");
              setOrder(o);
              await printReceipt(snapshot);
            })}><Printer size={17} />Print bill</button>
            <button className="danger" disabled={!order.number || t.paid + t.pending > 0} onClick={() => setDialog("cancel")}><X size={17} />Cancel</button>
          </div>
          {can("sales.take_payment") ? (
            !shift && can("cash.open_shift") ? (
              <div className="badge warn" style={{ whiteSpace: "normal", padding: "10px 12px" }}>Open your cash drawer (My cash) before taking payments.</div>
            ) : (
              <button className="primary big" disabled={t.total - t.paid - t.pending <= 0} onClick={() => setPaying(true)}>
                <CreditCard size={20} />PAY {ksh(Math.max(t.total - t.paid - t.pending, 0))}
              </button>
            )
          ) : (
            <div className="muted small">Order is saved and visible to the cashier under Open orders.</div>
          )}
        </div>
      </aside>

      {picker && (
        <Modal title={picker.name} onClose={() => setPicker(null)}>
          <div className="grid2">
            {picker.servings.filter((s) => s.is_active && s.price).map((s) => (
              <button key={s.id} className="big" onClick={() => { void add(picker, s); setPicker(null); }}>
                {s.name}<br /><span className="muted">{ksh(Math.round(Number(s.price) * 100))}</span>
              </button>
            ))}
          </div>
        </Modal>
      )}
      {paying && <PayDialog order={order} onClose={() => setPaying(false)} onPaid={afterPayment} />}
      {dialog === "discount" && selLine && (
        <DiscountDialog line={selLine} onClose={() => setDialog(null)} onApply={(cents) => run(async () => {
          setDialog(null);
          const pct = (cents / (selLine.qty * selLine.unit_price)) * 100;
          const lim = limitOf("sales.discount");
          let approvalId: string | undefined;
          if (!can("sales.discount.unlimited") && (lim === undefined || (lim !== null && pct > lim))) {
            const a = await requestApproval("sales.discount.unlimited", `${pct.toFixed(1)}% discount on ${selLine.description} (your limit ${lim ?? 0}%)`, { type: "order", id: order.id });
            if (!a) return;
            approvalId = a;
          }
          setOrder(await discountLine(order, selLine, cents, approvalId));
        })} />
      )}
      {dialog === "void" && selLine && (
        <VoidDialog line={selLine} committed={committed} isFood={products.find((p) => p.id === selLine.product_id)?.kind === "menu_item"}
          onClose={() => setDialog(null)} onVoid={(reason, wasted) => run(async () => {
            setDialog(null);
            let approvalId: string | undefined;
            if (committed) {
              const a = await authorize("sales.void_line", `Void ${selLine.description}`, { type: "order", id: order.id });
              if (!a.ok) return;
              approvalId = a.approvalId;
            }
            setOrder(await voidLine(order, selLine, reason, approvalId, wasted));
            setSel(null);
          })} />
      )}
      {dialog === "cancel" && (
        <Confirm text={`Cancel order ${order.number}? All items are voided and stock returned.`} yes="Cancel order" onNo={() => setDialog(null)}
          onYes={() => run(async () => {
            setDialog(null);
            const a = order.lines.some((l) => l.status === "active") ? await authorize("sales.cancel_order", `Cancel ${order.number}`, { type: "order", id: order.id }) : { ok: true };
            if (!a.ok) return;
            await cancelOrder(order, "Cancelled at POS", "approvalId" in a ? a.approvalId : undefined);
            toast("Order cancelled", "info");
            newOrder();
          })} />
      )}
      {dialog === "table" && (
        <Prompt title="Table" label="Table number / name" initial={order.table_label} onDone={(v) => run(async () => {
          setDialog(null);
          if (v !== null) setOrder(await updateOrderMeta(order, { table_label: v.trim(), order_type: "table" }));
        })} />
      )}
      {dialog === "customer" && (
        <Prompt title="Customer" label="Name for the tab" initial={order.customer_name} onDone={(v) => run(async () => {
          setDialog(null);
          if (v !== null) setOrder(await updateOrderMeta(order, { customer_name: v.trim() }));
        })} />
      )}
    </div>
  );
}

function DiscountDialog({ line, onClose, onApply }: { line: LineDoc; onClose: () => void; onApply: (cents: number) => void }) {
  const [mode, setMode] = useState<"pct" | "amt">("pct");
  const [v, setV] = useState("");
  const gross = Math.round(line.qty * line.unit_price);
  const cents = mode === "pct" ? Math.round((gross * Number(v || 0)) / 100) : Math.round(Number(v || 0) * 100);
  return (
    <Modal title={`Discount · ${line.description}`} onClose={onClose}>
      <div className="seg">
        <button className={mode === "pct" ? "on" : ""} onClick={() => setMode("pct")}>Percent</button>
        <button className={mode === "amt" ? "on" : ""} onClick={() => setMode("amt")}>Amount (KSh)</button>
      </div>
      <input autoFocus inputMode="decimal" value={v} onChange={(e) => setV(e.target.value.replace(/[^\d.]/g, ""))} placeholder={mode === "pct" ? "e.g. 10" : "e.g. 50"} />
      <div>Line {ksh(gross)} → <b>{ksh(Math.max(gross - cents, 0))}</b> <span className="muted">(−{ksh(cents)})</span></div>
      <button className="primary" disabled={cents <= 0 || cents > gross} onClick={() => onApply(cents)}>Apply discount</button>
    </Modal>
  );
}

function VoidDialog({ line, committed, isFood, onClose, onVoid }: { line: LineDoc; committed: boolean; isFood: boolean; onClose: () => void; onVoid: (reason: string, wasted: boolean) => void }) {
  const reasons = ["Customer changed mind", "Entered by mistake", "Item unavailable", "Quality complaint"];
  const [reason, setReason] = useState(committed ? "" : "Entered by mistake");
  const [wasted, setWasted] = useState(false);
  return (
    <Modal title={`${committed ? "Void" : "Remove"} · ${line.description}`} onClose={onClose}>
      {committed && <div className="warn">This order has been paid or billed — an administrator must approve the void.</div>}
      <div className="seg">{reasons.map((r) => <button key={r} className={reason === r ? "on" : ""} onClick={() => setReason(r)}>{r}</button>)}</div>
      <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason" />
      {isFood && (
        <label className="row" style={{ color: "var(--text)" }}>
          <input type="checkbox" style={{ width: 22, minHeight: 22 }} checked={wasted} onChange={(e) => setWasted(e.target.checked)} />
          Already prepared — record ingredients as kitchen wastage
        </label>
      )}
      <button className="danger big" disabled={!reason.trim()} onClick={() => onVoid(reason.trim(), wasted)}>{committed ? "Void line" : "Remove line"}</button>
    </Modal>
  );
}
