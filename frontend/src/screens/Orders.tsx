import { useLiveQuery } from "dexie-react-hooks";
import { ArrowRight, ClipboardList, Clock, HandCoins, Hourglass, Receipt } from "lucide-react";
import { useState } from "react";
import { Card, Empty, initials, Page, PageHeader, SearchBox, Stat, Stats, Tabs } from "../components/layout";
import { db } from "../lib/db";
import { amt, ksh } from "../lib/money";
import { totals } from "../lib/orders";

const OPEN = ["open", "partially_paid", "awaiting_verification"];
const STATUS: Record<string, [string, string]> = {
  open: ["Unpaid", "warn"], partially_paid: ["Part-paid", "info"], awaiting_verification: ["M-Pesa pending", "violet"],
};
type Filter = "all" | "open" | "partially_paid" | "awaiting_verification";

const age = (iso: string) => {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} m`;
};

export default function Orders({ onResume }: { onResume: (id: string) => void }) {
  const orders = useLiveQuery(() => db.orders.where("status").anyOf(OPEN).toArray(), []) ?? [];
  const users = useLiveQuery(() => db.users.toArray(), []) ?? [];
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const name = (id: string) => users.find((u) => u.id === id)?.name.replace(/\s*\(.*\)/, "") ?? "—";
  const active = orders.filter((o) => o.lines.some((l) => l.status === "active")).sort((a, b) => a.opened_at.localeCompare(b.opened_at));
  const due = (o: (typeof active)[0]) => { const t = totals(o); return t.total - t.paid - t.pending; };
  const outstanding = active.reduce((s, o) => s + Math.max(due(o), 0), 0);
  const pending = active.reduce((s, o) => s + totals(o).pending, 0);
  const oldest = active[0];
  const count = (f: Filter) => (f === "all" ? active.length : active.filter((o) => o.status === f).length);
  const needle = q.toLowerCase();
  const rows = active
    .filter((o) => filter === "all" || o.status === filter)
    .filter((o) => !q || [o.number, o.table_label, o.customer_name, String(o.short_no), name(o.opened_by)].some((v) => v.toLowerCase().includes(needle)));

  return (
    <Page>
      <PageHeader title="Open bills" sub="Bills that have not been paid yet." />
      <Stats>
        <Stat icon={ClipboardList} tone="blue" label="Open orders" value={active.length} />
        <Stat icon={HandCoins} tone="pink" label="Outstanding" value={<>{amt(outstanding)}<small>KES</small></>} />
        <Stat icon={Hourglass} tone="violet" label="M-Pesa awaiting verification" value={<>{amt(pending)}<small>KES</small></>} />
        <Stat icon={Clock} tone="amber" label="Oldest open" value={oldest ? age(oldest.opened_at) : "—"} />
      </Stats>
      <Card pad={false}>
        <div className="card-head">
          <Tabs value={filter} onChange={setFilter} items={[
            { id: "all", label: "All", count: count("all") },
            { id: "open", label: "Unpaid", count: count("open") },
            { id: "partially_paid", label: "Part-paid", count: count("partially_paid") },
            { id: "awaiting_verification", label: "M-Pesa pending", count: count("awaiting_verification") },
          ]} />
          <span className="grow" />
          <SearchBox value={q} onChange={setQ} placeholder="Search table or name" />
        </div>
        {rows.length ? (
          <div style={{ overflowX: "auto" }}>
            <table className="t">
              <thead><tr><th>Order</th><th className="hide-sm">Served by</th><th className="hide-sm">Items</th><th className="hide-sm">Open for</th><th>Status</th><th className="num">Balance</th><th className="hide-sm" /></tr></thead>
              <tbody>
                {rows.map((o) => {
                  const t = totals(o);
                  const [label, tone] = STATUS[o.status] ?? [o.status, ""];
                  const where = o.table_label ? `Table ${o.table_label}` : o.customer_name || o.order_type.replace("_", " ");
                  return (
                    <tr key={o.id} style={{ cursor: "pointer" }} onClick={() => onResume(o.id)}>
                      <td><div className="person"><span className="avatar soft">#{o.short_no}</span>
                        <div><div className="cell-main" style={{ textTransform: "capitalize" }}>{where}</div><div className="cell-sub">{o.number}<span className="mobile-sm"> · {age(o.opened_at)}</span></div></div></div></td>
                      <td className="hide-sm"><div className="person"><span className="avatar soft" style={{ width: 30, height: 30, fontSize: ".75em" }}>{initials(name(o.opened_by))}</span>{name(o.opened_by)}</div></td>
                      <td className="hide-sm">{o.lines.filter((l) => l.status === "active").length}</td>
                      <td className="muted hide-sm">{age(o.opened_at)}</td>
                      <td><span className={`badge ${tone}`}>{label}</span></td>
                      <td className="num"><div className="cell-main">{ksh(t.balance - t.pending)}</div><div className="cell-sub">of {amt(t.total)}</div></td>
                      <td className="num hide-sm"><button className="soft" onClick={(e) => { e.stopPropagation(); onResume(o.id); }}>Open <ArrowRight size={16} /></button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty icon={Receipt}>{active.length ? "No orders match this filter." : "No open bills right now."}</Empty>
        )}
      </Card>
    </Page>
  );
}
