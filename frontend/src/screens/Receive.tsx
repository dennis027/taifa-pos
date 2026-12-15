import { useLiveQuery } from "dexie-react-hooks";
import { useState } from "react";
import { AreaSwitch, PageHeader, SearchBox } from "../components/layout";
import { toBase, UnitSelect } from "../components/QtyInput";
import { db, getMeta, nextCounter, type Product } from "../lib/db";
import { emit } from "../lib/events";
import { uuidv7 } from "../lib/ids";
import { ksh } from "../lib/money";
import { session, toast } from "../lib/store";

interface Row { product: Product; qty: string; unit: string; cost: string }

/** Goods received note (works offline). Cost is per selected unit (e.g. per crate). */
export default function Receive() {
  const products = useLiveQuery(() => db.products.filter((p) => p.kind === "stock_item" || p.kind === "ingredient").toArray(), []) ?? [];
  const locations = useLiveQuery(() => db.locations.toArray(), []) ?? [];
  const [loc, setLoc] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [q, setQ] = useState("");
  const [dn, setDn] = useState("");
  const [note, setNote] = useState("");
  const location = loc || locations.find((l) => l.kind !== "kitchen")?.id || locations[0]?.id || "";
  const matches = q ? products.filter((p) => p.name.toLowerCase().includes(q.toLowerCase()) || p.sku.toLowerCase().includes(q.toLowerCase())).slice(0, 8) : [];
  const total = rows.reduce((s, r) => s + Number(r.qty) * Number(r.cost || 0), 0);
  const upd = (i: number, patch: Partial<Row>) => setRows(rows.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const submit = async () => {
    const branch = await getMeta<Record<string, string> | null>("branch", null);
    const device = await getMeta<Record<string, string> | null>("device", null);
    const user = session.get().user!;
    const actorToken = await getMeta<string>(`eventToken:${user.id}`, "");
    if (!actorToken) { toast("Sign in online once on this device before recording offline actions", "bad"); return; }
    await emit([], async () => {
      const n = await nextCounter("grnSeq");
      const number = `${branch?.code}-${device?.code}-GRN${String(n).padStart(5, "0")}`;
      await db.outbox.add({ device_seq: await nextCounter("deviceSeq"), event_id: uuidv7(), type: "grn.posted", occurred_at: new Date().toISOString(),
        actor_user_id: user.id, actor_token: actorToken, status: "pending", attempts: 0, payload: {
          grn_id: uuidv7(), number, location_id: location, delivery_note_no: dn, note,
          lines: rows.map((r) => ({ product_id: r.product.id, packaging_id: r.unit ? Number(r.unit) : null, qty: r.qty, unit_cost: r.cost || "0",
            qty_base: toBase(r.product, Number(r.qty), r.unit) })),
        } });
    });
    setRows([]); setDn(""); setNote("");
    toast("Delivery saved — stock updated", "ok");
  };
  return (
    <div className="page"><div className="col" style={{ maxWidth: 900 }}>
      <PageHeader title="New delivery" sub="Add what the supplier brought — in crates, cartons or single bottles."
        actions={<AreaSwitch value={location} onChange={setLoc} areas={locations} />} />
      <div className="panel col">
        <label>Delivery note number (optional)<input value={dn} onChange={(e) => setDn(e.target.value)} /></label>
        <SearchBox value={q} onChange={setQ} placeholder="Add a product…" />
        {matches.length > 0 && <div className="seg">{matches.map((p) => (
          <button key={p.id} onClick={() => { setRows([...rows, { product: p, qty: "1", unit: p.packagings.find((k) => k.is_purchase_unit)?.id.toString() ?? "", cost: "" }]); setQ(""); }}>{p.name}</button>
        ))}</div>}
        {rows.length > 0 && (
          <table className="t"><thead><tr><th>Product</th><th>Qty</th><th>Unit</th><th>Cost / unit</th><th className="num">Line</th><th /></tr></thead>
            <tbody>{rows.map((r, i) => (
              <tr key={i}>
                <td>{r.product.name}<div className="muted" style={{ fontSize: ".8em" }}>= {toBase(r.product, Number(r.qty), r.unit)} {r.product.base_unit}</div></td>
                <td><input inputMode="decimal" style={{ width: 90 }} value={r.qty} onChange={(e) => upd(i, { qty: e.target.value.replace(/[^\d.]/g, "") })} /></td>
                <td><UnitSelect product={r.product} unit={r.unit} onUnit={(u) => upd(i, { unit: u })} /></td>
                <td><input inputMode="decimal" style={{ width: 110 }} value={r.cost} placeholder="KSh" onChange={(e) => upd(i, { cost: e.target.value.replace(/[^\d.]/g, "") })} /></td>
                <td className="num">{ksh(Math.round(Number(r.qty) * Number(r.cost || 0) * 100))}</td>
                <td><button className="ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))}>✕</button></td>
              </tr>
            ))}</tbody></table>
        )}
        <label>Note<input value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <div className="row"><b className="grow">Total {ksh(Math.round(total * 100))}</b>
          <button className="primary big" disabled={!rows.length || rows.some((r) => !(Number(r.qty) > 0))} onClick={submit}>Post GRN</button></div>
      </div>
    </div></div>
  );
}
