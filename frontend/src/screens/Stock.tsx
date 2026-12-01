import { useLiveQuery } from "dexie-react-hooks";
import { AlertTriangle, ArchiveRestore, Boxes, CloudUpload, MoreVertical, PackageX, Pencil, Plus, Trash2, Warehouse } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Card, Empty, Page, PageHeader, SearchBox, Stat, Stats, Tabs } from "../components/layout";
import { db, getMeta, type Product } from "../lib/db";
import { describeQty, stockViews } from "../lib/stock";
import { can, session, syncState } from "../lib/store";
import { AddItemDialog, AdjustDialog, RemoveDialog, restoreItem } from "./StockManage";

type Filter = "all" | "low" | "out" | "archived";
const r2 = (n: number) => Math.round(n * 100) / 100;

function RowMenu({ onAdjust, onRemove }: { onAdjust: () => void; onRemove: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div ref={ref} style={{ position: "relative", display: "inline-block" }}>
      <button className="ghost icon" onClick={() => setOpen(!open)} aria-label="Item actions" aria-haspopup="menu" aria-expanded={open}><MoreVertical size={18} /></button>
      {open && (
        <div className="menu" role="menu" style={{ minWidth: 200 }}>
          <button role="menuitem" onClick={() => { setOpen(false); onAdjust(); }}><Pencil size={16} />Adjust quantity</button>
          <button role="menuitem" className="bad" onClick={() => { setOpen(false); onRemove(); }}><Trash2 size={16} />Remove item</button>
        </div>
      )}
    </div>
  );
}

export default function Stock() {
  const jwt = session.use((s) => s.jwt);
  const online = syncState.use((s) => s.hubReachable);
  const products = useLiveQuery(() => db.products.toArray(), []) ?? [];
  const locations = useLiveQuery(() => db.locations.toArray(), []) ?? [];
  const outbox = useLiveQuery(() => db.outbox.count(), []);
  const lastPull = useLiveQuery(() => getMeta<string>("lastPull", ""), [outbox]);
  const views = useLiveQuery(() => stockViews(), [outbox, lastPull]);
  const [loc, setLoc] = useState<string>("");
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [dialog, setDialog] = useState<null | { kind: "add" } | { kind: "adjust" | "remove"; product: Product; qty: number }>(null);
  const location = loc || locations.find((l) => l.allows_sales)?.id || locations[0]?.id || "";
  const locationObj = locations.find((l) => l.id === location);
  const manage = can("catalog.manage");
  const manageReady = manage && !!jwt && online;

  const stockItems = products.filter((p) => p.kind === "stock_item" || p.kind === "ingredient");
  const all = stockItems
    .filter((p) => p.is_active)
    .map((p) => {
      const v = views?.get(`${location}|${p.id}`) ?? { confirmed: 0, pending: 0, available: 0 };
      const state: Filter = v.available <= 0 ? "out" : v.available <= Number(p.min_stock) ? "low" : "all";
      return { p, v, state };
    })
    .filter(({ p, v }) => v.confirmed || v.pending || p.sale_location_id === location)
    .sort((a, b) => a.p.name.localeCompare(b.p.name));
  const archived = stockItems.filter((p) => !p.is_active).sort((a, b) => a.name.localeCompare(b.name));
  const match = (p: Product) => !q || p.name.toLowerCase().includes(q.toLowerCase()) || p.sku.toLowerCase().includes(q.toLowerCase());
  const rows = all.filter((r) => (filter === "all" || r.state === filter) && match(r.p));
  const pendingItems = all.filter((r) => r.v.pending).length;

  return (
    <Page>
      <PageHeader title="Stock levels"
        sub={<>Confirmed by the hub at {lastPull ? new Date(lastPull).toLocaleTimeString() : "—"}, plus this device's unsynced changes. Other devices' unsynced sales aren't included while offline.</>}
        actions={<>
          <select style={{ width: "auto", minWidth: 200 }} value={location} onChange={(e) => setLoc(e.target.value)} aria-label="Location">
            {locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
          {manage && (
            <button className="primary" disabled={!manageReady} title={manageReady ? "" : "Needs a connection to the hub"} onClick={() => setDialog({ kind: "add" })}>
              <Plus size={18} />Add stock item
            </button>
          )}
        </>} />
      {manage && !manageReady && <div className="badge warn" style={{ padding: "8px 12px", whiteSpace: "normal" }}>Adding, adjusting and removing items needs a connection to the hub — lock and log in again while connected.</div>}
      <Stats>
        <Stat icon={Boxes} tone="blue" label="Items here" value={all.length} />
        <Stat icon={AlertTriangle} tone="amber" label="Low stock" value={all.filter((r) => r.state === "low").length} />
        <Stat icon={PackageX} tone="pink" label="Out of stock" value={all.filter((r) => r.state === "out").length} />
        <Stat icon={CloudUpload} tone="violet" label="With unsynced changes" value={pendingItems} />
      </Stats>
      <Card pad={false}>
        <div className="card-head">
          <Tabs value={filter} onChange={setFilter} items={[
            { id: "all", label: "All", count: all.length },
            { id: "low", label: "Low", count: all.filter((r) => r.state === "low").length },
            { id: "out", label: "Out", count: all.filter((r) => r.state === "out").length },
            ...(manage ? [{ id: "archived" as Filter, label: "Archived", count: archived.length }] : []),
          ]} />
          <span className="grow" />
          <SearchBox value={q} onChange={setQ} placeholder="Search item or SKU" />
        </div>
        {filter === "archived" ? (
          archived.filter(match).length ? (
            <table className="t"><thead><tr><th>Item</th><th>Status</th><th /></tr></thead>
              <tbody>{archived.filter(match).map((p) => (
                <tr key={p.id}>
                  <td><div className="cell-main">{p.name}</div><div className="cell-sub">{p.sku}</div></td>
                  <td><span className="badge">Archived — history kept</span></td>
                  <td className="num"><button className="soft" disabled={!manageReady} onClick={() => void restoreItem(p)}><ArchiveRestore size={16} />Restore</button></td>
                </tr>
              ))}</tbody></table>
          ) : <Empty icon={Warehouse}>No archived items.</Empty>
        ) : rows.length ? (
          <div style={{ overflowX: "auto" }}>
            <table className="t">
              <thead><tr><th>Item</th><th className="num hide-sm">Confirmed</th><th className="num hide-sm">Pending</th><th className="num">Available</th><th>In packs</th><th>Status</th>{manage && <th />}</tr></thead>
              <tbody>
                {rows.map(({ p, v, state }) => (
                  <tr key={p.id}>
                    <td><div className="cell-main">{p.name}</div><div className="cell-sub">{p.sku} · {p.kind === "ingredient" ? "Ingredient" : "Stock item"}</div></td>
                    <td className="num hide-sm">{r2(v.confirmed)} <span className="muted">{p.base_unit}</span></td>
                    <td className={`num hide-sm ${v.pending ? "info" : "faint"}`}>{v.pending ? r2(v.pending) : "—"}</td>
                    <td className="num"><span className="cell-main">{r2(v.available)}</span> <span className="muted">{p.base_unit}</span></td>
                    <td>{describeQty(p, v.available)}</td>
                    <td><span className={`badge ${state === "out" ? "bad" : state === "low" ? "warn" : "ok"}`}>{state === "out" ? "Out of stock" : state === "low" ? "Low" : "In stock"}</span></td>
                    {manage && <td className="num">{manageReady && (
                      <RowMenu onAdjust={() => setDialog({ kind: "adjust", product: p, qty: v.confirmed })} onRemove={() => setDialog({ kind: "remove", product: p, qty: v.confirmed })} />
                    )}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty icon={Warehouse}>{all.length ? "No items match." : "No stock items at this location yet."}</Empty>}
      </Card>
      {dialog?.kind === "add" && <AddItemDialog defaultLocation={location} onClose={() => setDialog(null)} />}
      {dialog?.kind === "adjust" && locationObj && <AdjustDialog product={dialog.product} location={locationObj} current={dialog.qty} onClose={() => setDialog(null)} />}
      {dialog?.kind === "remove" && <RemoveDialog product={dialog.product} onHand={dialog.qty} onClose={() => setDialog(null)} />}
    </Page>
  );
}
