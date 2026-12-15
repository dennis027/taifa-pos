import { useLiveQuery } from "dexie-react-hooks";
import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "../components/layout";
import { Modal } from "../components/ui";
import { api, NetworkError } from "../lib/api";
import { db, getMeta, type Product } from "../lib/db";
import { emit } from "../lib/events";
import { uuidv7 } from "../lib/ids";
import { cached, offlineNote, QUEUED, saveChange } from "../lib/offline";
import { can, session, syncState, toast } from "../lib/store";
import { businessDay } from "../lib/orders";

interface Session { local?: boolean; id: string; location_id: string; location: string; kind: string; status: string; business_day: string; cutoff_at: string; counted_by: string; lines: Line[] | null; total_variance_value?: string }
interface Line { product_id: string; product?: string; unit?: string; opening?: string; received?: string; sold?: string; wastage?: string;
  transferred_out?: string; expected?: string; counted: string; variance?: string; variance_value?: string; explanation?: string; counted_display?: string }

const n = (v?: string) => (v === undefined ? "" : String(Math.round(Number(v) * 100) / 100));

/**
 * Counting works offline: a count done without the server is sent as one "stocktake.submitted" change when the
 * connection is back. Reviewing the differences needs the server (it compares against every sale in the branch).
 */
export default function Count() {
  const online = syncState.use((s) => s.hubReachable);
  const branch = useLiveQuery(() => getMeta<Record<string, string> | null>("branch", null), []);
  const locations = useLiveQuery(() => db.locations.toArray(), []) ?? [];
  const waiting = useLiveQuery(() => db.outbox.where("status").equals("pending").filter((e) => e.type === "stocktake.submitted").toArray(), []) ?? [];
  const [sessions, setSessions] = useState<Session[]>([]);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [active, setActive] = useState<Session | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    try {
      const r = await cached<Session[]>("counts", () => api<Session[]>("inventory/sessions/"));
      setSessions(r.data); setSavedAt(r.offline ? r.savedAt : null); setErr("");
    } catch (e) {
      if (e instanceof NetworkError) setSavedAt("");
      else setErr((e as Error).message);
    }
  }, []);
  useEffect(() => { void load(); }, [load, online]);

  const me = session.get().user;
  const localSession = async (location_id: string, kind: string): Promise<Session> => {
    const cutoff = new Date();
    const cutoff_at = cutoff.toISOString();
    return {
      local: true, id: uuidv7(), location_id, location: locations.find((l) => l.id === location_id)?.name ?? "", kind,
      status: "counting", business_day: businessDay(branch?.business_day_cutoff ?? "06:00", cutoff), cutoff_at,
      counted_by: me?.name ?? "", lines: null,
    };
  };
  const start = async (location_id: string, kind: string) => {
    if (!syncState.get().hubReachable || !session.get().jwt) return setActive(await localSession(location_id, kind));
    try {
      const s = await api<Session>("inventory/sessions/", { body: { location_id, kind } });
      setActive(s); void load();
    } catch (e) {
      if (e instanceof NetworkError) setActive(await localSession(location_id, kind));
      else toast((e as Error).message, "bad");
    }
  };
  const open = async (row: Session) => {
    try {
      setActive(await api<Session>(`inventory/sessions/${row.id}/`));
    } catch (e) {
      if (!(e instanceof NetworkError)) return toast((e as Error).message, "bad");
      if (row.status === "counting") setActive(row); // keep counting offline
      else toast("Checking a count needs the connection — the differences are worked out on the server", "warn");
    }
  };
  const pendingRows: Session[] = waiting.map((e) => {
    const p = e.payload as { session_id: string; location_id: string; kind: string; cutoff_at?: string };
    const cutoff_at = p.cutoff_at ?? e.occurred_at;
    return { local: true, id: p.session_id, location_id: p.location_id, location: locations.find((l) => l.id === p.location_id)?.name ?? "",
      kind: p.kind, status: "waiting to send", business_day: businessDay(branch?.business_day_cutoff ?? "06:00", new Date(cutoff_at)), cutoff_at, counted_by: "", lines: null };
  });
  const rows = [...pendingRows, ...sessions.filter((s) => !pendingRows.some((p) => p.id === s.id))];
  return (
    <div className="page"><div className="col">
      <PageHeader title="Stock take" sub="Count what is on the shelf. An administrator checks the differences." />
      {err && <div className="bad">{err}</div>}
      {savedAt !== null && <div className="badge warn" style={{ whiteSpace: "normal", padding: "8px 12px" }}>
        {savedAt ? offlineNote(savedAt) : "Offline"}. You can still count: it is sent when the connection is back.</div>}
      <div className="panel col">
        <h3>Start a count</h3>
        {locations.map((l) => (
          <div key={l.id} className="row wrap"><span className="grow" style={{ minWidth: 110, fontWeight: 600 }}>{l.name}</span>
            <button onClick={() => start(l.id, "opening")}>Opening</button>
            <button onClick={() => start(l.id, "closing")}>Closing</button>
            <button onClick={() => start(l.id, "spot")}>Spot check</button></div>
        ))}
      </div>
      <div className="panel" style={{ padding: 0, overflowX: "auto" }}>
        <table className="t"><thead><tr><th>Day</th><th>Location</th><th>Kind</th><th className="hide-sm">Counted by</th><th>Status</th><th /></tr></thead>
          <tbody>{rows.map((s) => (
            <tr key={s.id}><td>{s.business_day}</td><td>{s.location}</td><td>{s.kind}</td><td className="hide-sm">{s.counted_by}</td>
              <td><span className={`badge ${s.status === "approved" ? "ok" : s.status === "rejected" ? "bad" : "warn"}`}>{s.status}</span></td>
              <td>{!s.local && <button onClick={() => open(s)}>{s.status === "counting" ? "Continue" : s.status === "submitted" && can("inventory.count.approve") ? "Review" : "View"}</button>}</td></tr>
          ))}</tbody></table>
      </div>
      {active && active.status === "counting" && <CountEntry s={active} onDone={() => { setActive(null); void load(); }} />}
      {active && active.status !== "counting" && <Variance s={active} onDone={() => { setActive(null); void load(); }} />}
    </div></div>
  );
}

function CountEntry({ s, onDone }: { s: Session; onDone: () => void }) {
  const all = useLiveQuery(() => db.products.filter((p) => p.kind === "stock_item" || p.kind === "ingredient").toArray(), []) ?? [];
  const balances = useLiveQuery(() => db.balances.where("product_id").anyOf(all.map((p) => p.id)).toArray(), [all.length]) ?? [];
  const products = all.filter((p) => p.sale_location_id === s.location_id || balances.some((b) => b.product_id === p.id && b.location_id === s.location_id))
    .sort((a, b) => a.name.localeCompare(b.name));
  const [counts, setCounts] = useState<Record<string, Record<string, string>>>({});
  const [busy, setBusy] = useState(false);
  const packOf = (p: Product) => p.packagings.filter((k) => k.is_count_unit && Number(k.qty) > 1).sort((a, b) => Number(b.qty) - Number(a.qty))[0];
  const total = (p: Product) => {
    const c = counts[p.id];
    if (!c) return null;
    const pk = packOf(p);
    // Open bottle: entered in tenths of the pack (e.g. 0.3 of a 750ml bottle).
    return (Number(c.packs || 0) + Number(c.tenths || 0) / 10) * (pk ? Number(pk.qty) : 0) + Number(c.base || 0);
  };
  const set = (id: string, k: string, v: string) => setCounts({ ...counts, [id]: { ...counts[id], [k]: v.replace(/[^\d.]/g, "") } });
  const counted = products.filter((p) => total(p) !== null).length;
  return (
    <Modal title={`${s.kind} count · ${s.location}`} onClose={onDone} wide>
      <div className="muted">Blind count — expected quantities are hidden. Cut-off {new Date(s.cutoff_at).toLocaleTimeString()}. Counted {counted} / {products.length}.</div>
      {products.map((p) => {
        const pk = packOf(p);
        const isSpirit = pk && p.base_unit === "ml";
        return (
          <div key={p.id} className="row wrap" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
            <span className="grow" style={{ minWidth: 180 }}>{p.name}</span>
            {pk && <label style={{ width: 110 }}>{isSpirit ? "Sealed" : pk.unit}<input inputMode="numeric" value={counts[p.id]?.packs ?? ""} onChange={(e) => set(p.id, "packs", e.target.value)} /></label>}
            {isSpirit && <label style={{ width: 130 }}>Open bottle (tenths)<input inputMode="decimal" placeholder="0–10" value={counts[p.id]?.tenths ?? ""} onChange={(e) => set(p.id, "tenths", e.target.value)} /></label>}
            {!isSpirit && <label style={{ width: 110 }}>{p.base_unit}{pk ? " (loose)" : ""}<input inputMode="decimal" value={counts[p.id]?.base ?? ""} onChange={(e) => set(p.id, "base", e.target.value)} /></label>}
            <span className="muted" style={{ width: 110, textAlign: "right" }}>{total(p) !== null ? `= ${Math.round(total(p)! * 100) / 100} ${p.base_unit}` : "not counted"}</span>
          </div>
        );
      })}
      <button className="primary big" disabled={!counted || busy} onClick={async () => {
        setBusy(true);
        try {
          const list = products.filter((p) => total(p) !== null).map((p) => ({ product_id: p.id, counted_qty: String(total(p)), breakdown: counts[p.id] }));
          const event = { type: "stocktake.submitted", payload: { session_id: s.id, location_id: s.location_id, kind: s.kind,
            ...(s.local ? { cutoff_at: s.cutoff_at } : {}), counts: list } };
          // A count started offline only exists on this device: always queue it. Otherwise try the server first.
          const how = s.local ? (await emit([event]), "queued" as const)
            : await saveChange({ online: () => api(`inventory/sessions/${s.id}/submit/`, { body: { counts: list } }), event });
          toast(how === "saved" ? "Count submitted for review" : `Count submitted. ${QUEUED}`, how === "saved" ? "ok" : "warn");
          onDone();
        } catch (e) { toast((e as Error).message, "bad"); } finally { setBusy(false); }
      }}>Submit count ({counted} items)</button>
    </Modal>
  );
}

function Variance({ s, onDone }: { s: Session; onDone: () => void }) {
  const [expl, setExpl] = useState<Record<string, string>>({});
  if (!s.lines || s.lines[0]?.expected === undefined) {
    return <Modal title="Count submitted" onClose={onDone}><div>This count is awaiting admin review. Expected quantities are only visible to approvers.</div></Modal>;
  }
  const review = async (approve: boolean) => {
    try {
      await api(`inventory/sessions/${s.id}/review/`, { body: { approve, explanations: expl, note: approve ? "Approved" : "Recount required" } });
      toast(approve ? "Approved — adjustments posted" : "Count rejected", "ok");
      onDone();
    } catch (e) { toast((e as Error).message, "bad"); }
  };
  return (
    <Modal title={`Variance · ${s.location} · ${s.kind} ${s.business_day}`} onClose={onDone} wide>
      <div>Total variance value: <b className={Number(s.total_variance_value) < 0 ? "bad" : "ok"}>KSh {s.total_variance_value}</b></div>
      <div style={{ overflow: "auto" }}>
        <table className="t"><thead><tr><th>Product</th><th className="num">Opening</th><th className="num">+In</th><th className="num">−Sold</th><th className="num">−Waste</th>
          <th className="num">Expected</th><th className="num">Counted</th><th className="num">Variance</th><th className="num">KSh</th><th>Explanation</th></tr></thead>
          <tbody>{s.lines.map((l) => (
            <tr key={l.product_id}><td>{l.product} <span className="muted">({l.unit})</span></td><td className="num">{n(l.opening)}</td><td className="num">{n(l.received)}</td>
              <td className="num">{n(l.sold)}</td><td className="num">{n(l.wastage)}</td><td className="num">{n(l.expected)}</td><td className="num">{n(l.counted)}</td>
              <td className={`num ${Number(l.variance) < 0 ? "bad" : Number(l.variance) > 0 ? "warn" : ""}`}>{n(l.variance)}</td><td className="num">{l.variance_value}</td>
              <td>{s.status === "submitted" && Number(l.variance) !== 0
                ? <input value={expl[l.product_id] ?? l.explanation ?? ""} onChange={(e) => setExpl({ ...expl, [l.product_id]: e.target.value })} placeholder="Reason" />
                : l.explanation}</td></tr>
          ))}</tbody></table>
      </div>
      {s.status === "submitted" && can("inventory.count.approve") && (
        <div className="row"><button className="danger" onClick={() => review(false)}>Reject (recount)</button>
          <button className="primary grow" onClick={() => review(true)}>Approve & post adjustments</button></div>
      )}
    </Modal>
  );
}
