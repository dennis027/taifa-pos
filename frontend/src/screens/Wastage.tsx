import { useLiveQuery } from "dexie-react-hooks";
import { useState } from "react";
import { PageHeader, SearchBox } from "../components/layout";
import { toBase, UnitSelect } from "../components/QtyInput";
import { db, type Product } from "../lib/db";
import { emit } from "../lib/events";
import { uuidv7 } from "../lib/ids";
import { defaultLocationId } from "../lib/stock";
import { toast } from "../lib/store";

const REASONS: [string, string][] = [
  ["spillage", "Spilled"], ["breakage", "Broken"], ["expired", "Expired"], ["damaged", "Damaged"],
  ["kitchen_waste", "Kitchen waste"], ["complimentary", "Complimentary"], ["staff_consumption", "Staff meal/drink"],
];

interface Row { product: Product; qty: string; unit: string; reason: string }

export default function Wastage() {
  const products = useLiveQuery(() => db.products.filter((p) => p.kind === "stock_item" || p.kind === "ingredient").toArray(), []) ?? [];
  const locations = useLiveQuery(() => db.locations.toArray(), []) ?? [];
  const defLoc = useLiveQuery(() => defaultLocationId(), []);
  const [loc, setLoc] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [q, setQ] = useState("");
  const [note, setNote] = useState("");
  const location = loc || defLoc || locations[0]?.id || "";
  const matches = q ? products.filter((p) => p.name.toLowerCase().includes(q.toLowerCase())).slice(0, 8) : [];
  const valid = rows.length > 0 && rows.every((r) => Number(r.qty) > 0 && r.reason);
  const submit = async () => {
    const lines = rows.map((r) => ({ product_id: r.product.id, qty: String(toBase(r.product, Number(r.qty), r.unit)), qty_base: toBase(r.product, Number(r.qty), r.unit), reason: r.reason }));
    await emit([{ type: "wastage.recorded", payload: { wastage_id: uuidv7(), location_id: location, lines, note } }]);
    setRows([]); setNote("");
    toast("Wastage recorded — stock reduced, awaiting admin review", "ok");
  };
  return (
    <div className="page"><div className="col" style={{ maxWidth: 820 }}>
      <PageHeader title="Record wastage" sub="Spills, breakages, expired stock, comps and staff meals. Reduces stock — never counted as a sale. An administrator reviews every entry."
        actions={<select style={{ width: "auto", minWidth: 200 }} value={location} onChange={(e) => setLoc(e.target.value)} aria-label="Location">
          {locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
        </select>} />
      <div className="panel col">
        <SearchBox value={q} onChange={setQ} placeholder="Find a product to add…" />
        {matches.length > 0 && <div className="seg">{matches.map((p) => (
          <button key={p.id} onClick={() => { setRows([...rows, { product: p, qty: "1", unit: p.packagings.find((k) => k.unit === "btl")?.id.toString() ?? "", reason: "" }]); setQ(""); }}>{p.name}</button>
        ))}</div>}
        {rows.map((r, i) => (
          <div key={i} className="panel col" style={{ background: "var(--panel-2)", boxShadow: "none" }}>
            <div className="row"><b className="grow">{r.product.name}</b><button className="ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))}>✕</button></div>
            <div className="row">
              <input inputMode="decimal" style={{ width: 120 }} value={r.qty} onChange={(e) => setRows(rows.map((x, j) => j === i ? { ...x, qty: e.target.value.replace(/[^\d.]/g, "") } : x))} />
              <UnitSelect product={r.product} unit={r.unit} onUnit={(u) => setRows(rows.map((x, j) => j === i ? { ...x, unit: u } : x))} />
              <span className="muted">= {toBase(r.product, Number(r.qty), r.unit)} {r.product.base_unit}</span>
            </div>
            <div className="seg">{REASONS.map(([v, l]) => <button key={v} className={r.reason === v ? "on" : ""} onClick={() => setRows(rows.map((x, j) => j === i ? { ...x, reason: v } : x))}>{l}</button>)}</div>
          </div>
        ))}
        <label>Note<input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What happened?" /></label>
        <button className="primary big" disabled={!valid} onClick={submit}>Record wastage</button>
      </div>
    </div></div>
  );
}
