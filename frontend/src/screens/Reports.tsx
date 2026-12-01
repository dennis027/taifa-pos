import { useEffect, useState } from "react";
import { AlertTriangle, Banknote, Boxes, CalendarDays, CalendarRange, ClipboardCheck, Coins, Download, Percent, Receipt, TrendingUp, Undo2 } from "lucide-react";
import { Card, PageHeader, Stat, Stats } from "../components/layout";
import { api } from "../lib/api";
import { session } from "../lib/store";

interface Dash { business_day: string; sales_today: string; sales_week: string; sales_month: string; stock_value: string;
  low_stock: { product: string; location: string; qty: string }[]; slow_movers_30d: string[]; shifts_awaiting_review: number; open_alerts: number; critical_alerts: number }
interface Sales { revenue: string; tax: string; cost_of_sales: string; gross_profit_estimate: string; wastage_cost: string; expenses: string;
  net_operating_profit_estimate: string; orders: number; open_orders: number; outstanding_balance: string; discounts: string; voids: { count: number; value: string };
  by_department: { department: string; revenue: string }[]; by_payment_method: { method: string; status: string; amount: string; count: number }[];
  by_cashier: { name: string; total: string; orders: number }[]; top_products: { name: string; qty: string; revenue: string; cost: string }[];
  by_day: { business_day: string; total: string; orders: number }[] }

const fmt = (v: string) => Number(v).toLocaleString("en-KE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const today = () => new Date().toISOString().slice(0, 10);

export default function Reports() {
  const jwt = session.use((s) => s.jwt);
  const [dash, setDash] = useState<Dash | null>(null);
  const [from, setFrom] = useState(today());
  const [to, setTo] = useState(today());
  const [sales, setSales] = useState<Sales | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!jwt) return;
    api<Dash>("reports/dashboard/").then((d) => { setDash(d); setFrom(d.business_day); setTo(d.business_day); }).catch((e) => setErr(e.message));
  }, [jwt]);
  useEffect(() => {
    if (!jwt) return;
    api<Sales>("reports/sales/", { query: { from, to } }).then(setSales).catch((e) => setErr(e.message));
  }, [jwt, from, to]);
  if (!jwt) return <div className="page"><div className="panel">Reports need a connection to the branch hub. Lock and log in again while connected.</div></div>;
  const csv = async () => {
    const res = await api<Response>("reports/sales/", { query: { from, to, format: "csv" }, raw: true });
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: `product-sales-${from}-${to}.csv` });
    a.click(); URL.revokeObjectURL(url);
  };
  return (
    <div className="page"><div className="col" style={{ maxWidth: 1400 }}>
      {err && <div className="badge bad">{err}</div>}
      <PageHeader title="Dashboard" sub={dash ? `Business day ${dash.business_day} — sales, profit estimates, stock and things that need your attention.` : "Loading…"} />
      {dash && (
        <Stats>
          <Stat icon={Banknote} tone="blue" label="Sales today" value={<>{fmt(dash.sales_today)}<small>KES</small></>} />
          <Stat icon={CalendarDays} tone="green" label="This week" value={<>{fmt(dash.sales_week)}<small>KES</small></>} />
          <Stat icon={CalendarRange} tone="violet" label="This month" value={<>{fmt(dash.sales_month)}<small>KES</small></>} />
          <Stat icon={Boxes} tone="slate" label="Stock value (WAC)" value={<>{fmt(dash.stock_value)}<small>KES</small></>} />
          <Stat icon={ClipboardCheck} tone="amber" label="Shifts to review" value={dash.shifts_awaiting_review} />
          <Stat icon={AlertTriangle} tone="pink" label="Open alerts" value={dash.open_alerts} extra={dash.critical_alerts ? `${dash.critical_alerts} critical` : undefined} />
        </Stats>
      )}
      <PageHeader title="Sales report" sub="Revenue, VAT and profit estimates for the selected business days."
        actions={<>
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From" style={{ width: "auto" }} />
          <input type="date" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To" style={{ width: "auto" }} />
          <button className="outline" onClick={csv}><Download size={17} />Export CSV</button>
        </>} />
      {sales && (
        <>
          <Stats>
            <Stat icon={Banknote} tone="blue" label="Revenue (incl. VAT)" value={fmt(sales.revenue)} />
            <Stat icon={Percent} tone="slate" label="VAT" value={fmt(sales.tax)} />
            <Stat icon={Coins} tone="amber" label="Cost of sales (est.)" value={fmt(sales.cost_of_sales)} />
            <Stat icon={TrendingUp} tone="green" label="Gross profit (est.)" value={fmt(sales.gross_profit_estimate)} />
            <Stat icon={AlertTriangle} tone="pink" label="Wastage + expenses" value={fmt(String(Number(sales.wastage_cost) + Number(sales.expenses)))} />
            <Stat icon={TrendingUp} tone="violet" label="Net operating profit (est.)" value={fmt(sales.net_operating_profit_estimate)} />
            <Stat icon={Receipt} tone="blue" label="Orders" value={sales.orders} extra={`${sales.open_orders} open`} />
            <Stat icon={Undo2} tone="amber" label="Voids" value={sales.voids.count} extra={`discounts ${fmt(sales.discounts)}`} />
          </Stats>
          <div className="grid2">
            <Card title="By payment method" pad={false}><table className="t"><tbody>
              {!sales.by_payment_method.length && <tr><td className="muted">No payments in this period yet.</td></tr>}
              {sales.by_payment_method.map((p) => <tr key={p.method + p.status}><td style={{ textTransform: "capitalize" }}>{p.method === "mpesa" ? "M-Pesa" : p.method}{p.status !== "confirmed" && <span className="badge warn" style={{ marginLeft: 6 }}>{p.status}</span>}</td><td className="num">{p.count}</td><td className="num">{fmt(p.amount)}</td></tr>)}
            </tbody></table></Card>
            <Card title="By department & cashier" pad={false}><table className="t"><thead><tr><th>Department</th><th className="num">Revenue</th></tr></thead><tbody>
              {sales.by_department.map((d) => <tr key={d.department}><td style={{ textTransform: "capitalize" }}>{d.department}</td><td className="num">{fmt(d.revenue)}</td></tr>)}
            </tbody></table>
            <table className="t" style={{ borderTop: "1px solid var(--line)" }}><thead><tr><th>Cashier</th><th className="num">Orders</th><th className="num">Sales</th></tr></thead><tbody>
              {sales.by_cashier.map((c) => <tr key={c.name}><td>{c.name}</td><td className="num">{c.orders}</td><td className="num">{fmt(c.total)}</td></tr>)}
            </tbody></table></Card>
          </div>
          <Card title="Top products" pad={false}><div style={{ overflowX: "auto" }}><table className="t"><thead><tr><th>Product</th><th className="num">Qty</th><th className="num">Revenue</th><th className="num">Cost</th></tr></thead><tbody>
            {sales.top_products.map((p) => <tr key={p.name}><td>{p.name}</td><td className="num">{p.qty}</td><td className="num">{fmt(p.revenue)}</td><td className="num">{fmt(p.cost)}</td></tr>)}
          </tbody></table></div></Card>
        </>
      )}
      {dash && dash.low_stock.length > 0 && (
        <Card title="Low stock" pad={false}><table className="t"><tbody>
          {dash.low_stock.map((l) => <tr key={l.product + l.location}><td>{l.product}</td><td>{l.location}</td><td className="num warn">{l.qty}</td></tr>)}
        </tbody></table></Card>
      )}
    </div></div>
  );
}
