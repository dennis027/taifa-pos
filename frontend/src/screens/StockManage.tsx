import { useLiveQuery } from "dexie-react-hooks";
import { Beer, Carrot, ChevronDown, ChevronUp, Plus, Trash2, Wine } from "lucide-react";
import { useEffect, useState } from "react";
import { AreaSwitch } from "../components/layout";
import { Modal } from "../components/ui";
import { api } from "../lib/api";
import { db, type Location, type Product } from "../lib/db";
import { uuidv7 } from "../lib/ids";
import { QUEUED, saveChange } from "../lib/offline";
import { describeQty, unitWord } from "../lib/stock";
import { toast } from "../lib/store";
import { syncNow } from "../lib/sync";

interface Options { categories: { id: string; name: string; department_kind: string }[]; units: { code: string; name: string; dimension: string }[]; locations: { id: string; name: string; kind: string }[] }
/** Same list as the server's (apps/core/seeding.py UNITS); fixed, so it is available offline. */
const UNITS: Options["units"] = [
  { code: "btl", name: "Bottle", dimension: "count" }, { code: "crate", name: "Crate", dimension: "count" },
  { code: "carton", name: "Carton", dimension: "count" }, { code: "pc", name: "Piece", dimension: "count" },
  { code: "pack", name: "Pack", dimension: "count" }, { code: "plate", name: "Plate", dimension: "count" },
  { code: "ml", name: "Millilitre", dimension: "volume" }, { code: "l", name: "Litre", dimension: "volume" },
  { code: "g", name: "Gram", dimension: "mass" }, { code: "kg", name: "Kilogram", dimension: "mass" },
];
interface Serving { name: string; qty: string; price: string }

const cap = (w: string) => w.charAt(0).toUpperCase() + w.slice(1);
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
const done = (how: "saved" | "queued", text: string) => {
  toast(how === "saved" ? text : `${text}. ${QUEUED}`, how === "saved" ? "ok" : "warn");
  if (how === "saved") void refresh();
};

/* ---------------- Add stock item ---------------- */
type Preset = "bottles" | "spirits" | "ingredient";
const PRESETS: Record<Preset, { label: string; hint: string; icon: typeof Beer; kind: string; base_unit: string; pack_unit: string; pack_size: string; servings: Serving[] }> = {
  bottles: { label: "Bottles & cans", hint: "Beer, soda, water", icon: Beer, kind: "stock_item", base_unit: "btl", pack_unit: "crate", pack_size: "24", servings: SERVING_PRESETS.btl },
  spirits: { label: "Spirits & wine", hint: "Sold by tot, glass or bottle", icon: Wine, kind: "stock_item", base_unit: "ml", pack_unit: "btl", pack_size: "750", servings: SERVING_PRESETS.ml },
  ingredient: { label: "Kitchen ingredient", hint: "Used in meals, not sold alone", icon: Carrot, kind: "ingredient", base_unit: "g", pack_unit: "kg", pack_size: "1000", servings: [] },
};

export function AddItemDialog({ defaultLocation, onClose }: { defaultLocation: string; onClose: () => void }) {
  const [opt, setOpt] = useState<Options | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [more, setMore] = useState(false);
  const [preset, setPreset] = useState<Preset>("bottles");
  const [f, setF] = useState({
    name: "", kind: "stock_item", category_id: "", new_category: "", base_unit: "btl", pack_unit: "crate", pack_size: "24",
    location_id: defaultLocation, min_stock: "", opening_packs: "", opening_loose: "", cost_per_pack: "", sku: "",
  });
  const [servings, setServings] = useState<Serving[]>(SERVING_PRESETS.btl);
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }));
  const areaKind = (o: Options, locId: string) => (o.locations.find((l) => l.id === locId)?.kind === "kitchen" ? "restaurant" : "bar");
  const catsFor = (o: Options, locId: string) => o.categories.filter((c) => c.department_kind === areaKind(o, locId));

  // Categories and locations come from this device's copy of the catalogue, so the form also works offline.
  const local = useLiveQuery(async () => ({ categories: await db.categories.toArray(), locations: await db.locations.toArray(),
    products: await db.products.toArray() }), []);
  useEffect(() => {
    if (!local || opt) return;
    const o: Options = { categories: local.categories, units: UNITS, locations: local.locations };
    setOpt(o);
    setF((x) => {
      const loc = x.location_id || o.locations[0]?.id || "";
      return { ...x, location_id: loc, category_id: catsFor(o, loc)[0]?.id ?? o.categories[0]?.id ?? "__new" };
    });
  }, [local, opt]); // eslint-disable-line react-hooks/exhaustive-deps

  const choose = (p: Preset) => {
    const d = PRESETS[p];
    setPreset(p);
    setServings(d.servings.map((s) => ({ ...s })));
    setF((x) => {
      const loc = opt?.locations.find((l) => (p === "ingredient" ? l.kind === "kitchen" : l.kind !== "kitchen"))?.id ?? x.location_id;
      const cat = opt ? catsFor(opt, loc).find((c) => p !== "spirits" || /spirit|wine/i.test(c.name)) ?? catsFor(opt, loc)[0] : undefined;
      return { ...x, kind: d.kind, base_unit: d.base_unit, pack_unit: d.pack_unit, pack_size: d.pack_size, location_id: loc, category_id: cat?.id ?? "__new" };
    });
  };

  const packSize = f.pack_unit ? Number(f.pack_size || 0) : 0;
  const openingBase = Number(f.opening_packs || 0) * (packSize || 1) + Number(f.opening_loose || 0);
  const costPerBase = f.cost_per_pack ? Number(f.cost_per_pack) / (packSize || 1) : 0;
  const sellable = f.kind === "stock_item";
  const unitName = (c: string) => opt?.units.find((u) => u.code === c)?.name.toLowerCase() ?? c;
  const packWord = f.pack_unit ? `${unitName(f.pack_unit)}s` : unitName(f.base_unit) + "s";
  const priced = !sellable || servings.some((s) => Number(s.price) > 0);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const name = f.name.trim();
      if (local?.products.some((p) => p.is_active && p.name.toLowerCase() === name.toLowerCase())) {
        throw new Error(`An active item called “${name}” already exists`);
      }
      const body = {
        name, kind: f.kind, sku: f.sku, base_unit: f.base_unit, location_id: f.location_id,
        category_id: f.category_id === "__new" ? null : f.category_id, new_category: f.category_id === "__new" ? f.new_category : "",
        pack_unit: f.pack_unit || "", pack_size: f.pack_unit ? f.pack_size : "",
        min_stock: String(Number(f.min_stock || 0) * (packSize || 1)), cost_per_base: costPerBase.toFixed(4),
        opening_qty: String(openingBase), servings: sellable ? servings.filter((s) => Number(s.price) > 0) : [],
      };
      const productId = uuidv7();
      const newCategoryId = f.category_id === "__new" ? uuidv7() : null;
      const sold = body.servings.map((s) => ({ ...s, id: uuidv7() }));
      const loc = local?.locations.find((l) => l.id === f.location_id);
      const taxRate = local?.products.map((p) => Number(p.tax_rate)).reduce((a, b) => Math.max(a, b), 0) ?? 0;
      const how = await saveChange({
        online: () => api("catalog/products/", { body }),
        event: { type: "catalog.item_created", payload: { ...body, product_id: productId, new_category_id: newCategoryId, servings: sold } },
        apply: async () => {
          if (newCategoryId) {
            await db.categories.put({ id: newCategoryId, name: f.new_category.trim(), parent_id: null, sort: 99,
              department_kind: f.kind === "ingredient" || loc?.kind === "kitchen" ? "restaurant" : "bar" });
          }
          await db.products.put({
            id: productId, sku: f.sku.trim().toUpperCase(), name, category_id: newCategoryId ?? f.category_id, kind: f.kind as Product["kind"],
            base_unit: f.base_unit, tax_rate: f.kind === "stock_item" ? String(taxRate) : "0", is_active: true, min_stock: body.min_stock,
            image: null, sale_location_id: f.location_id, allow_negative: false, recipe: null,
            packagings: f.pack_unit ? [{ id: 0, unit: f.pack_unit, qty: f.pack_size, barcode: "", is_purchase_unit: true, is_count_unit: true }] : [],
            servings: sold.map((s, i) => ({ id: s.id, name: s.name, qty: s.qty, barcode: "", is_default: i === 0, price: s.price, is_active: true })),
          });
        },
      });
      done(how, `${name} added`);
      onClose();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const cats = opt ? catsFor(opt, f.location_id) : [];
  return (
    <Modal title="Add a new item" onClose={onClose} wide>
      {!opt ? <div className="muted">{err || "Loading…"}</div> : (
        <form className="col" style={{ gap: 18 }} onSubmit={submit}>
          <div className="col" style={{ gap: 8 }}>
            <span className="field-label">What are you adding?</span>
            <div className="preset-grid">
              {(Object.keys(PRESETS) as Preset[]).map((k) => {
                const P = PRESETS[k];
                return (
                  <button type="button" key={k} className={`preset${preset === k ? " on" : ""}`} onClick={() => choose(k)} aria-pressed={preset === k}>
                    <P.icon size={22} /><span><b>{P.label}</b><small>{P.hint}</small></span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid2">
            <label>Name<input autoFocus required value={f.name} onChange={(e) => set("name", e.target.value)}
              placeholder={preset === "spirits" ? "e.g. Smirnoff Vodka 750ml" : preset === "ingredient" ? "e.g. Beef" : "e.g. Heineken 330ml"} /></label>
            <label>Category
              <select value={f.category_id} onChange={(e) => set("category_id", e.target.value)}>
                {cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                <option value="__new">+ New category…</option>
              </select>
            </label>
            {f.category_id === "__new" && <label>New category name<input required value={f.new_category} onChange={(e) => set("new_category", e.target.value)} /></label>}
          </div>

          {sellable && !more && (
            <div className="grid2">
              {servings.map((s, i) => (
                <label key={i}>{servings.length > 1 ? `Price — ${s.name}` : "Selling price"} (KSh)
                  <input inputMode="decimal" required={servings.length === 1} value={s.price} placeholder={servings.length > 1 ? "Leave empty if not sold" : "e.g. 350"}
                    onChange={(e) => setServings(servings.map((x, j) => j === i ? { ...x, price: num(e.target.value) } : x))} />
                </label>
              ))}
            </div>
          )}

          <div className="grid2">
            <label>How many {packWord} do you have now?
              <input inputMode="decimal" value={f.opening_packs} onChange={(e) => set("opening_packs", num(e.target.value))} placeholder="0" />
            </label>
            <label>Buying price per {f.pack_unit ? unitName(f.pack_unit) : unitName(f.base_unit)} (KSh)
              <input inputMode="decimal" value={f.cost_per_pack} onChange={(e) => set("cost_per_pack", num(e.target.value))} placeholder="Optional" />
            </label>
          </div>

          <button type="button" className="ghost" style={{ alignSelf: "flex-start" }} onClick={() => setMore(!more)} aria-expanded={more}>
            {more ? <ChevronUp size={16} /> : <ChevronDown size={16} />}{more ? "Fewer options" : "More options"}
          </button>

          {more && (
            <div className="col" style={{ gap: 16 }}>
              <div className="grid2">
                <div className="col" style={{ gap: 6 }}>
                  <span className="field-label">Sold from</span>
                  <AreaSwitch value={f.location_id} onChange={(id) => setF((x) => ({ ...x, location_id: id, category_id: catsFor(opt, id)[0]?.id ?? "__new" }))} areas={opt.locations} />
                </div>
                <label>Low-stock warning below ({packWord})
                  <input inputMode="decimal" value={f.min_stock} onChange={(e) => set("min_stock", num(e.target.value))} placeholder="e.g. 2" />
                </label>
                <label>Smallest unit
                  <select value={f.base_unit} onChange={(e) => set("base_unit", e.target.value)}>
                    {opt.units.map((u) => <option key={u.code} value={u.code}>{u.name}</option>)}
                  </select>
                </label>
                <label>Comes in packs of
                  <div className="row">
                    <select value={f.pack_unit} onChange={(e) => set("pack_unit", e.target.value)} style={{ flex: 1 }}>
                      <option value="">No pack</option>
                      {opt.units.filter((u) => u.code !== f.base_unit).map((u) => <option key={u.code} value={u.code}>{u.name}</option>)}
                    </select>
                    {f.pack_unit && <input inputMode="decimal" style={{ width: 90 }} value={f.pack_size} onChange={(e) => set("pack_size", num(e.target.value))} aria-label="Pack size" />}
                  </div>
                </label>
                {f.pack_unit && <label>Extra loose {unitName(f.base_unit)}s on hand
                  <input inputMode="decimal" value={f.opening_loose} onChange={(e) => set("opening_loose", num(e.target.value))} placeholder="0" /></label>}
                <label>Item code (optional)<input value={f.sku} onChange={(e) => set("sku", e.target.value)} placeholder="Made automatically" /></label>
              </div>
              {f.pack_unit && <div className="muted small">1 {unitName(f.pack_unit)} = {f.pack_size || "?"} {unitName(f.base_unit)}s</div>}

              {sellable && (
                <div className="panel col" style={{ background: "var(--panel-2)", boxShadow: "none" }}>
                  <div className="row"><h3 className="grow">Selling sizes & prices</h3>
                    <button type="button" onClick={() => setServings([...servings, { name: "", qty: "", price: "" }])}><Plus size={16} />Add size</button></div>
                  {servings.map((s, i) => (
                    <div key={i} className="row wrap">
                      <input style={{ flex: 2, minWidth: 140 }} value={s.name} placeholder="Name (e.g. Bottle)" onChange={(e) => setServings(servings.map((x, j) => j === i ? { ...x, name: e.target.value } : x))} aria-label="Size name" />
                      <input style={{ width: 110 }} inputMode="decimal" value={s.qty} placeholder={`uses (${f.base_unit})`} onChange={(e) => setServings(servings.map((x, j) => j === i ? { ...x, qty: num(e.target.value) } : x))} aria-label="Stock used per sale" />
                      <input style={{ width: 130 }} inputMode="decimal" value={s.price} placeholder="Price KSh" onChange={(e) => setServings(servings.map((x, j) => j === i ? { ...x, price: num(e.target.value) } : x))} aria-label="Price" />
                      {servings.length > 1 && <button type="button" className="ghost icon" onClick={() => setServings(servings.filter((_, j) => j !== i))} aria-label="Remove size"><Trash2 size={16} /></button>}
                    </div>
                  ))}
                  <div className="muted small">The middle box is how much stock one sale uses, e.g. a 30 ml tot from a 750 ml bottle.</div>
                </div>
              )}
            </div>
          )}

          {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
          <div className="row">
            <span className="grow" />
            <button type="button" onClick={onClose}>Cancel</button>
            <button className="primary" disabled={busy || !f.name.trim() || !priced}>{busy ? "Saving…" : "Add item"}</button>
          </div>
        </form>
      )}
    </Modal>
  );
}

/* ---------------- One-tap reason ---------------- */
function ReasonPicker({ options, value, onChange }: { options: string[]; value: string; onChange: (v: string) => void }) {
  const [other, setOther] = useState(false);
  return (
    <div className="col" style={{ gap: 8 }}>
      <span className="field-label">Reason</span>
      <div className="seg">
        {options.map((o) => <button type="button" key={o} className={!other && value === o ? "on" : ""} onClick={() => { setOther(false); onChange(o); }}>{o}</button>)}
        <button type="button" className={other ? "on" : ""} onClick={() => { setOther(true); onChange(""); }}>Other</button>
      </div>
      {other && <input autoFocus value={value} onChange={(e) => onChange(e.target.value)} placeholder="Type the reason" aria-label="Reason" />}
    </div>
  );
}

/* ---------------- Adjust quantity ---------------- */
export function AdjustDialog({ product, location, current, onClose }: { product: Product; location: Location; current: number; onClose: () => void }) {
  const pack = product.packagings.filter((p) => p.is_count_unit && Number(p.qty) > 1).sort((a, b) => Number(b.qty) - Number(a.qty))[0];
  const [packs, setPacks] = useState(pack ? String(Math.floor(current / Number(pack.qty))) : "");
  const [loose, setLoose] = useState(String(Math.round((pack ? current % Number(pack.qty) : current) * 100) / 100));
  const [reason, setReason] = useState("Counted it");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const target = (pack ? Number(packs || 0) * Number(pack.qty) : 0) + Number(loose || 0);
  const diff = Math.round((target - current) * 100) / 100;
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      const body = { location_id: location.id, quantity: String(target), reason };
      const how = await saveChange({
        online: () => api(`catalog/products/${product.id}/stock-level/`, { body }),
        // base_delta lets this device show the new level before the server confirms it (lib/stock.ts).
        event: { type: "stock.level_set", payload: { ...body, product_id: product.id, base_delta: target - current } },
      });
      done(how, `${product.name} set to ${describeQty(product, target)}`);
      onClose();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Modal title={`Change quantity · ${product.name}`} onClose={onClose}>
      <div className="muted">The system has <b>{describeQty(product, current)}</b>. How many are there really?</div>
      <div className="row">
        {pack && <label className="grow">{cap(unitWord(pack.unit, 2))}<input inputMode="decimal" value={packs} onChange={(e) => setPacks(num(e.target.value))} /></label>}
        <label className="grow">{pack ? `+ Loose ${unitWord(product.base_unit, 2)}` : cap(unitWord(product.base_unit, 2))}<input inputMode="decimal" value={loose} onChange={(e) => setLoose(num(e.target.value))} /></label>
      </div>
      <div>New quantity: <b>{describeQty(product, target)}</b> {diff !== 0 && <span className={diff < 0 ? "bad" : "ok"}>({diff > 0 ? "+" : ""}{diff} {unitWord(product.base_unit, diff)})</span>}</div>
      <ReasonPicker options={["Counted it", "Fixing a mistake", "New stock arrived"]} value={reason} onChange={setReason} />
      {reason === "New stock arrived" && <div className="muted small">Tip: next time use <b>New delivery</b> — it also records what you paid, so profit in Reports is right.</div>}
      {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
      <button className="primary" onClick={submit} disabled={busy || !reason.trim() || diff === 0}>{busy ? "Saving…" : "Save"}</button>
    </Modal>
  );
}

/* ---------------- Remove item ---------------- */
export function RemoveDialog({ product, onHand, onClose }: { product: Product; onHand: number; onClose: () => void }) {
  const [reason, setReason] = useState("Not selling it anymore");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      let result = "removed";
      const how = await saveChange({
        online: async () => { result = (await api<{ result: string }>(`catalog/products/${product.id}/`, { method: "DELETE", body: { reason } })).result; },
        event: { type: "catalog.item_removed", payload: { product_id: product.id, reason } },
        apply: async () => { await db.products.update(product.id, { is_active: false }); },
      });
      done(how, result === "deleted" ? `${product.name} deleted` : `${product.name} removed`);
      onClose();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Modal title={`Remove ${product.name}?`} onClose={onClose}>
      <div>It will no longer show when selling or in the stock list.</div>
      <ul className="muted" style={{ margin: 0, paddingLeft: 20 }}>
        <li>If it was never sold, received or counted, it is deleted completely.</li>
        <li>Otherwise its past sales stay in reports, and you can bring it back from the <b>Removed</b> tab.</li>
        {onHand !== 0 && <li className="warn">The <b>{describeQty(product, onHand)}</b> left in stock will be cleared.</li>}
      </ul>
      <ReasonPicker options={["Not selling it anymore", "Added by mistake"]} value={reason} onChange={setReason} />
      {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
      <div className="row"><button className="grow" onClick={onClose}>Keep it</button>
        <button className="danger grow" disabled={busy || !reason.trim()} onClick={submit}><Trash2 size={16} />{busy ? "Removing…" : "Remove item"}</button></div>
    </Modal>
  );
}

export async function restoreItem(product: Product) {
  try {
    const how = await saveChange({
      online: () => api(`catalog/products/${product.id}/restore/`, { method: "POST" }),
      event: { type: "catalog.item_restored", payload: { product_id: product.id } },
      apply: async () => { await db.products.update(product.id, { is_active: true }); },
    });
    done(how, `${product.name} restored`);
  } catch (e) { toast((e as Error).message, "bad"); }
}
