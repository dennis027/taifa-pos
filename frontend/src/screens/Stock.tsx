import { useLiveQuery } from "dexie-react-hooks";
import { AlertTriangle, Boxes, CloudUpload, PackageX, Warehouse } from "lucide-react";
import { useState } from "react";
import { Card, Empty, Page, PageHeader, SearchBox, Stat, Stats, Tabs } from "../components/layout";
import { db, getMeta } from "../lib/db";
import { describeQty, stockViews } from "../lib/stock";

type Filter = "all" | "low" | "out";
const r2 = (n: number) => Math.round(n * 100) / 100;

export default function Stock() {
  const products = useLiveQuery(() => db.products.toArray(), []) ?? [];
  const locations = useLiveQuery(() => db.locations.toArray(), []) ?? [];
  const outbox = useLiveQuery(() => db.outbox.count(), []);
  const lastPull = useLiveQuery(() => getMeta<string>("lastPull", ""), [outbox]);
  const views = useLiveQuery(() => stockViews(), [outbox, lastPull]);
  const [loc, setLoc] = useState<string>("");
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const location = loc || locations.find((l) => l.allows_sales)?.id || locations[0]?.id || "";

  const all = products
    .filter((p) => p.kind === "stock_item" || p.kind === "ingredient")
    .map((p) => {
      const v = views?.get(`${location}|${p.id}`) ?? { confirmed: 0, pending: 0, available: 0 };
      const state: Filter = v.available <= 0 ? "out" : v.available <= Number(p.min_stock) ? "low" : "all";
      return { p, v, state };
    })
    .filter(({ p, v }) => v.confirmed || v.pending || p.sale_location_id === location)
    .sort((a, b) => a.p.name.localeCompare(b.p.name));
  const rows = all.filter((r) => (filter === "all" || r.state === filter) && (!q || r.p.name.toLowerCase().includes(q.toLowerCase()) || r.p.sku.toLowerCase().includes(q.toLowerCase())));
  const pendingItems = all.filter((r) => r.v.pending).length;

  return (
    <Page>
      <PageHeader title="Stock levels"
        sub={<>Confirmed by the hub at {lastPull ? new Date(lastPull).toLocaleTimeString() : "—"}, plus this device's unsynced changes. Other devices' unsynced sales aren't included while offline.</>}
        actions={<select style={{ width: "auto", minWidth: 200 }} value={location} onChange={(e) => setLoc(e.target.value)} aria-label="Location">
          {locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
        </select>} />
      <Stats>
        <Stat icon={Boxes} tone="blue" label="Products here" value={all.length} />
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
          ]} />
          <span className="grow" />
          <SearchBox value={q} onChange={setQ} placeholder="Search product or SKU" />
        </div>
        {rows.length ? (
          <div style={{ overflowX: "auto" }}>
            <table className="t">
              <thead><tr><th>Product</th><th className="num hide-sm">Confirmed</th><th className="num hide-sm">Pending</th><th className="num">Available</th><th>In packs</th><th>Status</th></tr></thead>
              <tbody>
                {rows.map(({ p, v, state }) => (
                  <tr key={p.id}>
                    <td><div className="cell-main">{p.name}</div><div className="cell-sub">{p.sku} · {p.kind === "ingredient" ? "Ingredient" : "Stock item"}</div></td>
                    <td className="num hide-sm">{r2(v.confirmed)} <span className="muted">{p.base_unit}</span></td>
                    <td className={`num hide-sm ${v.pending ? "info" : "faint"}`}>{v.pending ? r2(v.pending) : "—"}</td>
                    <td className="num"><span className="cell-main">{r2(v.available)}</span> <span className="muted">{p.base_unit}</span></td>
                    <td>{describeQty(p, v.available)}</td>
                    <td><span className={`badge ${state === "out" ? "bad" : state === "low" ? "warn" : "ok"}`}>{state === "out" ? "Out of stock" : state === "low" ? "Low" : "In stock"}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty icon={Warehouse}>No stock matches.</Empty>}
      </Card>
    </Page>
  );
}
