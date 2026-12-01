import { useLiveQuery } from "dexie-react-hooks";
import { useEffect, useState } from "react";
import { Bell, CloudUpload, OctagonAlert, Wifi, WifiOff } from "lucide-react";
import { PageHeader, Stat, Stats } from "../components/layout";
import { api } from "../lib/api";
import { db, getMeta, setMeta } from "../lib/db";
import { can, session, syncState, toast } from "../lib/store";
import { syncNow } from "../lib/sync";

interface Alert { id: string; kind_label: string; severity: string; message: string; created_at: string }

export default function SyncScreen() {
  const s = syncState.use((x) => x);
  const jwt = session.use((x) => x.jwt);
  const rejected = useLiveQuery(() => db.outbox.where("status").equals("rejected").toArray(), []) ?? [];
  const pending = useLiveQuery(() => db.outbox.where("status").equals("pending").limit(50).toArray(), []) ?? [];
  const server = useLiveQuery(() => getMeta<string>("serverUrl", ""), []);
  const device = useLiveQuery(() => getMeta<Record<string, string> | null>("device", null), []);
  const autoPrint = useLiveQuery(() => getMeta<boolean>("autoPrint", true), []);
  const paper = useLiveQuery(() => getMeta<string>("paperWidth", "80mm"), []);
  const [alerts, setAlerts] = useState<Alert[] | null>(null);
  const loadAlerts = () => api<Alert[]>("sync/alerts/").then(setAlerts).catch(() => setAlerts(null));
  useEffect(() => { if (jwt && can("sync.resolve_alerts")) void loadAlerts(); }, [jwt]);

  const exportDiag = async () => {
    const data = { exported_at: new Date().toISOString(), device, server, outbox: await db.outbox.toArray() };
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    Object.assign(document.createElement("a"), { href: url, download: `taifa-outbox-${device?.code ?? "device"}.json` }).click();
  };
  return (
    <div className="page"><div className="col" style={{ maxWidth: 900 }}>
      <PageHeader title="Sync & settings" sub={`${device?.name ?? "This device"} (${device?.code ?? "—"}) · ${server}`}
        actions={<button className="primary" disabled={s.syncing} onClick={() => void syncNow()}>{s.syncing ? "Syncing…" : "Sync now"}</button>} />
      <Stats>
        <Stat icon={s.hubReachable ? Wifi : WifiOff} tone={s.hubReachable ? "green" : "amber"} label="Hub" value={s.hubReachable ? "Connected" : "Unreachable"} />
        <Stat icon={CloudUpload} tone="blue" label="Waiting to upload" value={s.pending} />
        <Stat icon={OctagonAlert} tone="pink" label="Rejected" value={s.rejected} />
        <Stat icon={Bell} tone="violet" label="Open alerts at branch" value={s.openAlerts} />
      </Stats>
      <div className="panel col">
        <h3>Connection</h3>
        <div>Hub: <b className={s.hubReachable ? "ok" : "warn"}>{s.hubReachable ? "● connected" : "○ unreachable"}</b> <span className="muted">({server})</span></div>
        <div>Last successful sync: {s.lastSyncAt ? new Date(s.lastSyncAt).toLocaleString() : "never"}</div>
        <div>Waiting to upload: <b>{s.pending}</b> · Rejected: <b className={s.rejected ? "bad" : ""}>{s.rejected}</b> · Open alerts at branch: {s.openAlerts}</div>
        {s.lastError && <div className="bad">Last error: {s.lastError}</div>}
      </div>

      {rejected.length > 0 && (
        <div className="panel col">
          <h3 className="bad">Rejected by the server ({rejected.length})</h3>
          <p className="muted" style={{ margin: 0 }}>These were not applied. They stay on this device until an administrator reviews them — export diagnostics and send to support if unclear.</p>
          {rejected.map((e) => <div key={e.event_id}><code>{e.type}</code> #{e.device_seq} · {new Date(e.occurred_at).toLocaleString()} — <span className="bad">{e.reason}</span></div>)}
        </div>
      )}
      {pending.length > 0 && (
        <div className="panel col"><h3>Pending ({s.pending})</h3>
          {pending.slice(0, 20).map((e) => <div key={e.event_id} className="muted"><code>{e.type}</code> #{e.device_seq} · {new Date(e.occurred_at).toLocaleTimeString()}{e.attempts ? ` · ${e.attempts} attempts${e.reason ? ` (${e.reason})` : ""}` : ""}</div>)}
        </div>
      )}
      {alerts && (
        <div className="panel col"><div className="row"><h3 className="grow">Branch alerts ({alerts.length})</h3>
          {alerts.length > 0 && <button onClick={async () => { await api("sync/alerts/", { body: { ids: alerts.map((a) => a.id), note: "Reviewed" } }); toast("Alerts resolved", "ok"); void loadAlerts(); }}>Mark all reviewed</button>}</div>
          {alerts.map((a) => <div key={a.id}><span className={`badge ${a.severity === "critical" ? "bad" : a.severity === "warning" ? "warn" : "info"}`}>{a.kind_label}</span> {a.message} <span className="muted">· {new Date(a.created_at).toLocaleString()}</span></div>)}
        </div>
      )}
      <div className="panel col"><h3>Printing</h3>
        <label className="check"><input type="checkbox" checked={!!autoPrint} onChange={(e) => void setMeta("autoPrint", e.target.checked)} /> Print receipt automatically after payment</label>
        <div className="seg">{["58mm", "80mm", "A4"].map((w) => <button key={w} className={paper === w ? "on" : ""} onClick={() => void setMeta("paperWidth", w)}>{w}</button>)}</div>
      </div>
      <div className="row"><button onClick={exportDiag}>Export diagnostics</button></div>
    </div></div>
  );
}
