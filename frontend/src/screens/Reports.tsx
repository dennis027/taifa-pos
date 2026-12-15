import {
  AlertTriangle, ArrowDownRight, ArrowUpRight, Boxes, ClipboardCheck, Download, Minus, PackageX, Table2,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { ColumnChart, compact, RankBars, Sparkline, SplitBar, TrendChart } from "../components/charts";
import { Card, initials, Page, PageHeader, Stat, Stats } from "../components/layout";
import { api } from "../lib/api";
import { cached, offlineNote } from "../lib/offline";
import { session, syncState } from "../lib/store";

interface Kpi { value: string | number; previous: string | number; change_pct: number | null }
interface Analytics {
  from: string; to: string; days: number; previous: { from: string; to: string };
  kpis: Record<"revenue" | "orders" | "avg_ticket" | "gross_profit" | "items_sold" | "discounts" | "wastage" | "voids", Kpi>;
  daily: { day: string; revenue: string; orders: number; gross_profit: string }[];
  hourly: { hour: number; revenue: string }[];
  payment_mix: { method: string; amount: string; count: number }[];
  payments_unverified: { amount: string; count: number };
  departments: { department: string; revenue: string }[];
  categories: { name: string; department: string; revenue: string }[];
  top_products: { product_id: string; name: string; category: string; qty: string; revenue: string; cost: string; margin_pct: number | null }[];
  staff: { user_id: string; name: string; order_value_opened: string; orders_opened: number; items_entered: string;
    discounts_on_active_lines: string; confirmed_collections: string; confirmed_payments: number }[];
  losses: { wastage_total: string; wastage_by_reason: { reason: string; value: string; count: number }[]; count_variance_value: string; voids: number };
}
interface Dash { business_day: string; stock_value: string; low_stock: { product: string; location: string; qty: string }[];
  slow_movers_30d: string[]; shifts_awaiting_review: number; open_alerts: number; critical_alerts: number }

const METHODS = ["cash", "mpesa", "card", "bank"] as const;
const METHOD_LABEL: Record<string, string> = { cash: "Cash", mpesa: "M-Pesa", card: "Card", bank: "Bank transfer" };
const REASON: Record<string, string> = { spillage: "Spilled", breakage: "Broken", expired: "Expired", damaged: "Damaged",
  kitchen_waste: "Kitchen waste", complimentary: "Complimentary", staff_consumption: "Staff meals/drinks", void_after_prep: "Voided after preparation" };
const ksh = (n: number) => `KSh ${n.toLocaleString("en-KE", { maximumFractionDigits: 0 })}`;
const money = (v: string | number) => Number(v).toLocaleString("en-KE", { minimumFractionDigits: 0, maximumFractionDigits: 0 });
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (s: string, n: number) => { const d = new Date(`${s}T12:00:00`); d.setDate(d.getDate() + n); return iso(d); };
const dayLabel = (s: string, long = false) => new Date(`${s}T12:00:00`).toLocaleDateString("en-KE", long ? { weekday: "short", day: "numeric", month: "short" } : { day: "numeric", month: "short" });

type Preset = "today" | "yesterday" | "7d" | "30d" | "month" | "custom";

function Delta({ k, goodWhenUp = true }: { k: Kpi; goodWhenUp?: boolean }) {
  if (k.change_pct === null) return <span className="delta flat">no earlier data</span>;
  const up = k.change_pct > 0, flat = Math.abs(k.change_pct) < 0.05;
  const cls = flat ? "flat" : up === goodWhenUp ? "up" : "down";
  const Icon = flat ? Minus : up ? ArrowUpRight : ArrowDownRight;
  return <span className={`delta ${cls}`}><Icon size={14} />{Math.abs(k.change_pct)}% vs previous</span>;
}

function KpiTile({ label, value, k, goodWhenUp, spark, note }: { label: string; value: string; k: Kpi; goodWhenUp?: boolean; spark?: number[]; note?: string }) {
  return (
    <div className="kpi-tile">
      <div className="k">{label}</div>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-end" }}>
        <div className="v">{value}</div>
        {spark && <Sparkline values={spark} />}
      </div>
      <div className="foot"><Delta k={k} goodWhenUp={goodWhenUp} />{note && <span className="muted small">{note}</span>}</div>
    </div>
  );
}

/** Save every date preset on this device while online, so Reports also open offline. */
async function prefetch(today: string) {
  const ranges = [[today, today], [addDays(today, -1), addDays(today, -1)], [addDays(today, -6), today], [addDays(today, -29), today],
    [`${today.slice(0, 8)}01`, today]];
  for (const [from, to] of ranges) {
    await cached(`reports:${from}:${to}`, () => api("reports/analytics/", { query: { from, to } })).catch(() => undefined);
  }
}

export default function Reports() {
  const jwt = session.use((s) => s.jwt);
  const online = syncState.use((s) => s.hubReachable);
  const prefetched = useRef(false);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [dash, setDash] = useState<Dash | null>(null);
  const [data, setData] = useState<Analytics | null>(null);
  const [preset, setPreset] = useState<Preset>("7d");
  const [range, setRange] = useState<{ from: string; to: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [showTable, setShowTable] = useState(false);

  // Online: fresh figures, saved on this device. Offline: the last saved figures, marked with their time.
  useEffect(() => {
    cached<Dash>("reports:dashboard", () => api<Dash>("reports/dashboard/")).then(({ data: d, offline }) => {
      setDash(d);
      setRange((r) => r ?? { from: addDays(d.business_day, -6), to: d.business_day });
      if (!offline && !prefetched.current) { prefetched.current = true; void prefetch(d.business_day); } // presets work offline later
    }).catch((e) => setErr(e.message));
  }, [jwt, online]);
  useEffect(() => {
    if (!range) return;
    setLoading(true);
    cached<Analytics>(`reports:${range.from}:${range.to}`, () => api<Analytics>("reports/analytics/", { query: range }))
      .then((r) => { setData(r.data); setSavedAt(r.offline ? r.savedAt : null); setErr(""); })
      .catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [jwt, range, online]);

  const choose = (p: Preset) => {
    if (!dash) return;
    const t = dash.business_day;
    setPreset(p);
    if (p === "today") setRange({ from: t, to: t });
    if (p === "yesterday") setRange({ from: addDays(t, -1), to: addDays(t, -1) });
    if (p === "7d") setRange({ from: addDays(t, -6), to: t });
    if (p === "30d") setRange({ from: addDays(t, -29), to: t });
    if (p === "month") setRange({ from: `${t.slice(0, 8)}01`, to: t });
  };

  const csv = async () => {
    if (!range) return;
    const res = await api<Response>("reports/sales/", { query: { ...range, format: "csv" }, raw: true });
    const url = URL.createObjectURL(await res.blob());
    Object.assign(document.createElement("a"), { href: url, download: `product-sales-${range.from}-${range.to}.csv` }).click();
    URL.revokeObjectURL(url);
  };

  const view = useMemo(() => {
    if (!data) return null;
    const k = data.kpis;
    const revenue = Number(k.revenue.value), gp = Number(k.gross_profit.value);
    const mix = new Map(data.payment_mix.map((p) => [p.method, Number(p.amount)]));
    const deptRev = new Map(data.departments.map((d) => [d.department, Number(d.revenue)]));
    return { k, revenue, gp, mix, deptRev, singleDay: data.days === 1 };
  }, [data]);


  const hourly = data ? data.hourly.map((h) => ({ x: String(h.hour), label: `${String(h.hour).padStart(2, "0")}:00`, value: Number(h.revenue) })) : [];
  return (
    <Page>
      <PageHeader title="Reports"
        sub={data ? <>Business days {dayLabel(data.from, true)} – {dayLabel(data.to, true)}, compared with {dayLabel(data.previous.from)} – {dayLabel(data.previous.to)}.{loading && " Updating…"}</> : "Loading…"}
        actions={<button className="outline" onClick={csv} disabled={!range || savedAt !== null}><Download size={17} />Export CSV</button>} />
      {savedAt !== null && <div className="badge warn" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{offlineNote(savedAt)}.</div>}

      <div className="presets" role="group" aria-label="Date range">
        <div className="tabs">
          {([["today", "Today"], ["yesterday", "Yesterday"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["month", "This month"]] as [Preset, string][]).map(([p, l]) => (
            <button key={p} className={preset === p ? "on" : ""} onClick={() => choose(p)}>{l}</button>
          ))}
        </div>
        {range && <>
          <input type="date" aria-label="From" style={{ width: "auto" }} value={range.from} max={range.to}
            onChange={(e) => { if (e.target.value) { setPreset("custom"); setRange({ ...range, from: e.target.value }); } }} />
          <span className="muted">to</span>
          <input type="date" aria-label="To" style={{ width: "auto" }} value={range.to} min={range.from}
            onChange={(e) => { if (e.target.value) { setPreset("custom"); setRange({ ...range, to: e.target.value }); } }} />
        </>}
      </div>

      {err && <div className="badge bad" style={{ padding: "8px 12px" }}>{err}</div>}

      {data && view && (
        <>
          <div className="kpi-grid">
            <KpiTile label="Revenue (incl. VAT)" value={ksh(view.revenue)} k={view.k.revenue} spark={view.singleDay ? undefined : data.daily.map((d) => Number(d.revenue))} />
            <KpiTile label="Orders" value={String(view.k.orders.value)} k={view.k.orders} spark={view.singleDay ? undefined : data.daily.map((d) => d.orders)} />
            <KpiTile label="Average ticket" value={ksh(Number(view.k.avg_ticket.value))} k={view.k.avg_ticket} />
            <KpiTile label="Gross profit (est.)" value={ksh(view.gp)} k={view.k.gross_profit}
              note={view.revenue ? `${Math.round((view.gp / view.revenue) * 100)}% of revenue` : undefined} />
            <KpiTile label="Items sold" value={compact(Number(view.k.items_sold.value))} k={view.k.items_sold} />
            <KpiTile label="Wastage" value={ksh(Number(view.k.wastage.value))} k={view.k.wastage} goodWhenUp={false} note={`${view.k.voids.value} voided line${view.k.voids.value === 1 ? "" : "s"}`} />
          </div>

          <div className="chart-grid">
            <div className="span-8">
              <Card title={view.singleDay ? "Revenue by hour" : "Revenue by day"} actions={!view.singleDay && (
                <button className="ghost" onClick={() => setShowTable(!showTable)} aria-pressed={showTable}><Table2 size={16} />{showTable ? "Chart" : "Table"}</button>
              )}>
                {view.singleDay ? (
                  <ColumnChart label="Revenue by hour of day" format={ksh} data={hourly} />
                ) : showTable ? (
                  <div style={{ maxHeight: 260, overflow: "auto" }}>
                    <table className="t"><thead><tr><th>Business day</th><th className="num">Orders</th><th className="num">Revenue</th><th className="num">Gross profit (est.)</th></tr></thead>
                      <tbody>{data.daily.map((d) => <tr key={d.day}><td>{dayLabel(d.day, true)}</td><td className="num">{d.orders}</td><td className="num">{money(d.revenue)}</td><td className="num">{money(d.gross_profit)}</td></tr>)}</tbody></table>
                  </div>
                ) : (
                  <TrendChart label="Revenue by business day" format={ksh}
                    data={data.daily.map((d) => ({ x: d.day, label: dayLabel(d.day), value: Number(d.revenue), sub: `${d.orders} orders` }))} />
                )}
              </Card>
            </div>
            <div className="span-4">
              <Card title="How customers paid">
                <SplitBar label="Payment method mix" format={ksh}
                  parts={METHODS.filter((m) => m === "cash" || m === "mpesa" || view.mix.get(m)).map((m, i) => ({ key: m, label: METHOD_LABEL[m], value: view.mix.get(m) ?? 0, slot: i }))} />
                {data.payments_unverified.count > 0 && (
                  <div className="badge warn" style={{ whiteSpace: "normal", padding: "8px 10px" }}>
                    <AlertTriangle size={14} /> {ksh(Number(data.payments_unverified.amount))} in {data.payments_unverified.count} M-Pesa payment(s) not yet verified — not counted above.
                  </div>
                )}
              </Card>
            </div>

            {!view.singleDay && (
              <div className="span-6">
                <Card title="Busiest hours"><ColumnChart label="Revenue by hour of day across the period" format={ksh} data={hourly} /></Card>
              </div>
            )}
            <div className={view.singleDay ? "span-12" : "span-6"}>
              <Card title="Bar vs restaurant">
                <SplitBar label="Revenue by department" format={ksh}
                  parts={[{ key: "bar", label: "Bar", value: view.deptRev.get("bar") ?? 0, slot: 0 },
                    { key: "restaurant", label: "Restaurant", value: view.deptRev.get("restaurant") ?? 0, slot: 1 }]} />
                <RankBars format={ksh} empty="No sales in this period."
                  rows={data.categories.slice(0, 6).map((c) => ({ key: c.name, label: c.name, sub: c.department === "bar" ? "Bar" : "Restaurant", value: Number(c.revenue) }))} />
              </Card>
            </div>

            <div className="span-6">
              <Card title="Best-selling products">
                <RankBars format={ksh} empty="No sales in this period."
                  rows={data.top_products.map((p) => ({
                    key: p.product_id, label: p.name, value: Number(p.revenue),
                    sub: `${p.qty} sold · ${p.category}${p.margin_pct !== null ? ` · ${p.margin_pct}% margin` : ""}`,
                  }))} />
              </Card>
            </div>
            <div className="span-6">
              <Card title="Staff activity · recorded actions" pad={false}>
                {data.staff.length ? (
                  <div style={{ overflowX: "auto" }}>
                    <table className="t">
                      <thead><tr><th>Staff</th><th className="num">Orders opened</th><th className="num">Order value</th>
                        <th className="num">Qty entered</th><th className="num">Discounts</th><th className="num">Collections</th></tr></thead>
                      <tbody>{data.staff.map((s) => (
                        <tr key={s.user_id}>
                          <td><div className="person"><span className="avatar soft" style={{ width: 30, height: 30, fontSize: ".75em" }}>{initials(s.name)}</span>{s.name}</div></td>
                          <td className="num">{s.orders_opened}</td><td className="num">{money(s.order_value_opened)}</td>
                          <td className="num">{s.items_entered}</td><td className="num">{money(s.discounts_on_active_lines)}</td>
                          <td className="num cell-main">{money(s.confirmed_collections)}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                ) : <div className="card-body muted">No sales in this period.</div>}
              </Card>
            </div>

            <div className="span-6">
              <Card title="Stock losses">
                <div className="row wrap" style={{ gap: 24 }}>
                  <div><div className="muted small">Wastage</div><div style={{ fontSize: "1.3em", fontWeight: 700 }}>{ksh(Number(data.losses.wastage_total))}</div></div>
                  <div><div className="muted small">Count variances (approved)</div>
                    <div style={{ fontSize: "1.3em", fontWeight: 700 }} className={Number(data.losses.count_variance_value) < 0 ? "bad" : ""}>{ksh(Number(data.losses.count_variance_value))}</div></div>
                  <div><div className="muted small">Voided lines</div><div style={{ fontSize: "1.3em", fontWeight: 700 }}>{data.losses.voids}</div></div>
                </div>
                <RankBars format={ksh} empty="No wastage recorded in this period."
                  rows={data.losses.wastage_by_reason.map((w) => ({ key: w.reason, label: REASON[w.reason] ?? w.reason, sub: `${w.count} entr${w.count === 1 ? "y" : "ies"}`, value: Number(w.value) }))} />
              </Card>
            </div>
            <div className="span-6">
              <Card title="Needs attention">
                {dash && (
                  <Stats>
                    <Stat icon={ClipboardCheck} tone="amber" label="Shifts to review" value={dash.shifts_awaiting_review} />
                    <Stat icon={AlertTriangle} tone="pink" label="Open alerts" value={dash.open_alerts} extra={dash.critical_alerts ? `${dash.critical_alerts} critical` : undefined} />
                    <Stat icon={PackageX} tone="violet" label="Low stock" value={dash.low_stock.length} />
                    <Stat icon={Boxes} tone="slate" label="Stock value (WAC)" value={compact(Number(dash.stock_value))} />
                  </Stats>
                )}
                {dash && dash.low_stock.length > 0 && (
                  <table className="t"><tbody>{dash.low_stock.slice(0, 6).map((l) => (
                    <tr key={l.product + l.location}><td>{l.product}</td><td className="muted">{l.location}</td><td className="num"><span className="badge warn">{l.qty} left</span></td></tr>
                  ))}</tbody></table>
                )}
                {dash && dash.slow_movers_30d.length > 0 && (
                  <div className="muted small">No sales in 30 days: {dash.slow_movers_30d.slice(0, 8).join(", ")}</div>
                )}
              </Card>
            </div>
          </div>
        </>
      )}
    </Page>
  );
}
