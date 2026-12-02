import { Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { AreaSwitch } from "../components/layout";
import { Modal } from "../components/ui";
import { api } from "../lib/api";
import type { Location, Product } from "../lib/db";
import { describeQty } from "../lib/stock";
import { toast } from "../lib/store";
import { syncNow } from "../lib/sync";

interface Options { categories: { id: string; name: string }[]; units: { code: string; name: string; dimension: string }[]; locations: { id: string; name: string; kind: string }[] }
interface Serving { name: string; qty: string; price: string }

const num = (v: string) => v.replace(/[^\d.]/g, "");
const SERVING_PRESETS: Record<string, Serving[]> = {
  btl: [{ name: "Bottle", qty: "1", price: "" }],
  ml: [{ name: "Single tot (30ml)", qty: "30", price: "" }, { name: "Double (60ml)", qty: "60", price: "" }, { name: "Bottle", qty: "750", price: "" }],
  pc: [{ name: "Piece", qty: "1", price: "" }],
  plate: [{ name: "Plate", qty: "1", price: "" }],
};

async function refresh() {
  await syncNow(); // pull the updated catalogue and stock onto this device
}

/* ---------------- Add stock item ---------------- */
export function AddItemDialog({ defaultLocation, onClose }: { defaultLocation: string; onClose: () => void }) {
  const [opt, setOpt] = useState<Options | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({
    name: "", kind: "stock_item", category_id: "", new_category: "", base_unit: "btl", pack_unit: "crate", pack_size: "24",
    location_id: defaultLocation, min_stock: "", opening_packs: "", opening_loose: "", cost_per_pack: "", sku: "",
  });
  const [servings, setServings] = useState<Serving[]>(SERVING_PRESETS.btl);
  useEffect(() => {
    api<Options>("catalog/options/").then((o) => { setOpt(o); setF((x) => ({ ...x, category_id: o.categories[0]?.id ?? "", location_id: x.location_id || o.locations[0]?.id || "" })); })
      .catch((e) => setErr(e.message));
  }, []);
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }));
  const packSize = f.pack_unit ? Number(f.pack_size || 0) : 0;
  const openingBase = Number(f.opening_packs || 0) * (packSize || 1) + Number(f.opening_loose || 0);
  const costPerBase = f.cost_per_pack ? Number(f.cost_per_pack) / (packSize || 1) : 0;
  const sellable = f.kind === "stock_item";

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      await api("catalog/products/", { body: {
        name: f.name, kind: f.kind, sku: f.sku, base_unit: f.base_unit, location_id: f.location_id,
        category_id: f.category_id === "__new" ? null : f.category_id, new_category: f.category_id === "__new" ? f.new_category : "",
        pack_unit: f.pack_unit || "", pack_size: f.pack_unit ? f.pack_size : "",
        min_stock: String(Number(f.min_stock || 0) * (packSize || 1)), cost_per_base: costPerBase.toFixed(4),
        opening_qty: String(openingBase), servings: sellable ? servings : [],
      } });
      toast(`${f.name} added${openingBase ? ` with ${openingBase} ${f.base_unit} in stock` : ""}`, "ok");
      await refresh();
      onClose();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const unitName = (c: string) => opt?.units.find((u) => u.code === c)?.name.toLowerCase() ?? c;
  return (
    <Modal title="Add stock item" onClose={onClose} wide>
      {!opt ? <div className="muted">{err || "Loading…"}</div> : (
        <form className="col" style={{ gap: 16 }} onSubmit={submit}>
          <div className="grid2">
            <label>Item name<input autoFocus required value={f.name} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Heineken 330ml" /></label>
            <label>Type
              <select value={f.kind} onChange={(e) => set("kind", e.target.value)}>
                <option value="stock_item">Sold as-is (drinks, packaged items)</option>
                <option value="ingredient">Ingredient (used in recipes, not sold)</option>
              </select>
            </label>
            <label>Category
              <select value={f.category_id} onChange={(e) => set("category_id", e.target.value)}>
                {opt.categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                <option value="__new">+ New category…</option>
              </select>
            </label>
            {f.category_id === "__new" && <label>New category name<input required value={f.new_category} onChange={(e) => set("new_category", e.target.value)} /></label>}
            <div className="col" style={{ gap: 6 }}>
              <span className="field-label">Sold from</span>
              <AreaSwitch value={f.location_id} onChange={(id) => set("location_id", id)} areas={opt.locations} />
            </div>
          </div>

          <div className="panel col" style={{ background: "var(--panel-2)", boxShadow: "none" }}>
            <h3>Units</h3>
            <div className="grid2">
              <label>Counted in (smallest unit)
                <select value={f.base_unit} onChange={(e) => { set("base_unit", e.target.value); if (SERVING_PRESETS[e.target.value]) setServings(SERVING_PRESETS[e.target.value]);
                  if (e.target.value === "ml") { set("pack_unit", "btl"); set("pack_size", "750"); } }}>
                  {opt.units.map((u) => <option key={u.code} value={u.code}>{u.name} ({u.code})</option>)}
                </select>
              </label>
              <label>Bought / counted in packs of
                <div className="row">
                  <select value={f.pack_unit} onChange={(e) => set("pack_unit", e.target.value)} style={{ flex: 1 }}>
                    <option value="">No pack</option>
                    {opt.units.filter((u) => u.code !== f.base_unit).map((u) => <option key={u.code} value={u.code}>{u.name}</option>)}
                  </select>
                  {f.pack_unit && <input inputMode="decimal" style={{ width: 90 }} value={f.pack_size} onChange={(e) => set("pack_size", num(e.target.value))} aria-label="Pack size" />}
                </div>
              </label>
            </div>
            {f.pack_unit && <div className="muted small">1 {unitName(f.pack_unit)} = {f.pack_size || "?"} {f.base_unit}</div>}
          </div>

          <div className="grid2">
            <label>Opening stock {f.pack_unit ? `(${unitName(f.pack_unit)}s)` : `(${f.base_unit})`}
              <input inputMode="decimal" value={f.opening_packs} onChange={(e) => set("opening_packs", num(e.target.value))} placeholder="0" />
            </label>
            {f.pack_unit && <label>+ loose ({f.base_unit})<input inputMode="decimal" value={f.opening_loose} onChange={(e) => set("opening_loose", num(e.target.value))} placeholder="0" /></label>}
            <label>Buying cost per {f.pack_unit ? unitName(f.pack_unit) : f.base_unit} (KSh)
              <input inputMode="decimal" value={f.cost_per_pack} onChange={(e) => set("cost_per_pack", num(e.target.value))} placeholder="e.g. 4,800" />
            </label>
            <label>Low-stock alert below ({f.pack_unit ? `${unitName(f.pack_unit)}s` : f.base_unit})
              <input inputMode="decimal" value={f.min_stock} onChange={(e) => set("min_stock", num(e.target.value))} placeholder="e.g. 2" />
            </label>
          </div>

          {sellable && (
            <div className="panel col" style={{ background: "var(--panel-2)", boxShadow: "none" }}>
              <div className="row"><h3 className="grow">Selling sizes & prices</h3>
                <button type="button" onClick={() => setServings([...servings, { name: "", qty: "", price: "" }])}><Plus size={16} />Add size</button></div>
              {servings.map((s, i) => (
                <div key={i} className="row wrap">
                  <input style={{ flex: 2, minWidth: 140 }} value={s.name} placeholder="Name (e.g. Bottle)" onChange={(e) => setServings(servings.map((x, j) => j === i ? { ...x, name: e.target.value } : x))} aria-label="Size name" />
                  <input style={{ width: 110 }} inputMode="decimal" value={s.qty} placeholder={`qty (${f.base_unit})`} onChange={(e) => setServings(servings.map((x, j) => j === i ? { ...x, qty: num(e.target.value) } : x))} aria-label="Quantity per sale" />
                  <input style={{ width: 130 }} inputMode="decimal" value={s.price} placeholder="Price KSh" onChange={(e) => setServings(servings.map((x, j) => j === i ? { ...x, price: num(e.target.value) } : x))} aria-label="Price" />
                  {servings.length > 1 && <button type="button" className="ghost icon" onClick={() => setServings(servings.filter((_, j) => j !== i))} aria-label="Remove size"><Trash2 size={16} /></button>}
                </div>
              ))}
              <div className="muted small">Quantity is how much of the stock one sale uses, e.g. a 30 ml tot from a 750 ml bottle.</div>
            </div>
          )}
          {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
          <div className="row">
            <span className="muted small grow">{openingBase ? `Opening stock: ${openingBase} ${f.base_unit}` : "No opening stock — receive goods later."}</span>
            <button type="button" onClick={onClose}>Cancel</button>
            <button className="primary" disabled={busy || !f.name.trim()}>{busy ? "Saving…" : "Add item"}</button>
          </div>
        </form>
      )}
    </Modal>
  );
}

/* ---------------- Adjust quantity ---------------- */
export function AdjustDialog({ product, location, current, onClose }: { product: Product; location: Location; current: number; onClose: () => void }) {
  const pack = product.packagings.filter((p) => p.is_count_unit && Number(p.qty) > 1).sort((a, b) => Number(b.qty) - Number(a.qty))[0];
  const [packs, setPacks] = useState(pack ? String(Math.floor(current / Number(pack.qty))) : "");
  const [loose, setLoose] = useState(String(Math.round((pack ? current % Number(pack.qty) : current) * 100) / 100));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const target = (pack ? Number(packs || 0) * Number(pack.qty) : 0) + Number(loose || 0);
  const diff = Math.round((target - current) * 100) / 100;
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      await api(`catalog/products/${product.id}/stock-level/`, { body: { location_id: location.id, quantity: String(target), reason } });
      toast(`${product.name} set to ${describeQty(product, target)}`, "ok");
      await refresh();
      onClose();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Modal title={`Adjust stock · ${product.name}`} onClose={onClose}>
      <div className="muted">At {location.name}: currently <b>{describeQty(product, current)}</b>. Enter what is actually there.</div>
      <div className="row">
        {pack && <label className="grow">{pack.unit}s<input inputMode="decimal" value={packs} onChange={(e) => setPacks(num(e.target.value))} /></label>}
        <label className="grow">{pack ? `+ loose ${product.base_unit}` : product.base_unit}<input inputMode="decimal" value={loose} onChange={(e) => setLoose(num(e.target.value))} /></label>
      </div>
      <div>New quantity: <b>{describeQty(product, target)}</b> <span className={diff < 0 ? "bad" : diff > 0 ? "ok" : "muted"}>({diff > 0 ? "+" : ""}{diff} {product.base_unit})</span></div>
      <label>Reason (required — kept in the audit log)<input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Recount after delivery, opening stock correction" /></label>
      {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
      <div className="muted small">For deliveries use <b>Receive goods</b>, and for breakages use <b>Wastage</b>, so reports show the right reason.</div>
      <button className="primary" onClick={submit} disabled={busy || !reason.trim() || diff === 0}>{busy ? "Saving…" : "Save adjustment"}</button>
    </Modal>
  );
}

/* ---------------- Remove item ---------------- */
export function RemoveDialog({ product, onHand, onClose }: { product: Product; onHand: number; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      const r = await api<{ result: string }>(`catalog/products/${product.id}/`, { method: "DELETE", body: { reason } });
      toast(r.result === "deleted" ? `${product.name} deleted` : `${product.name} archived — history kept`, "ok");
      await refresh();
      onClose();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Modal title={`Remove ${product.name}?`} onClose={onClose}>
      <div>It will disappear from the POS and the stock list on every device.</div>
      <ul className="muted" style={{ margin: 0, paddingLeft: 20 }}>
        <li>If it was never sold, received or counted, it is deleted completely.</li>
        <li>Otherwise it is <b>archived</b>: its sales and stock history stay in reports and the audit log, and you can restore it from the Archived tab.</li>
        {onHand !== 0 && <li className="warn">The remaining <b>{describeQty(product, onHand)}</b> will be written off as a stock adjustment.</li>}
      </ul>
      <label>Reason (required)<input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Discontinued, added by mistake" /></label>
      {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
      <div className="row"><button className="grow" onClick={onClose}>Keep it</button>
        <button className="danger grow" disabled={busy || !reason.trim()} onClick={submit}><Trash2 size={16} />{busy ? "Removing…" : "Remove item"}</button></div>
    </Modal>
  );
}

export async function restoreItem(product: Product) {
  try {
    await api(`catalog/products/${product.id}/restore/`, { method: "POST" });
    toast(`${product.name} restored`, "ok");
    await refresh();
  } catch (e) { toast((e as Error).message, "bad"); }
}
