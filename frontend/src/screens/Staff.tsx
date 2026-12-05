import { KeyRound, Lock, Pencil, ShieldCheck, UserPlus, UserRound, Users, Warehouse } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Card, Empty, initials, Page, PageHeader } from "../components/layout";
import { Modal } from "../components/ui";
import { api } from "../lib/api";
import { session, syncState, toast } from "../lib/store";
import { syncNow } from "../lib/sync";

interface Member { id: string; name: string; phone: string; role: string; is_active: boolean; locked: boolean; has_pin: boolean; last_login: string | null }

const ROLES = [
  { id: "Waiter", label: "Waiter", hint: "Takes orders and payments", icon: UserRound },
  { id: "Storekeeper", label: "Storekeeper", hint: "Records deliveries and stock", icon: Warehouse },
  { id: "Administrator", label: "Admin", hint: "Everything, incl. staff & reports", icon: ShieldCheck },
] as const;
const roleLabel = (r: string) => ROLES.find((x) => x.id === r)?.label ?? (r || "—");
const digits = (v: string) => v.replace(/\D/g, "").slice(0, 6);

function RolePicker({ value, onChange }: { value: string; onChange: (r: string) => void }) {
  return (
    <div className="col" style={{ gap: 8 }}>
      <span className="field-label">Job</span>
      <div className="preset-grid">
        {ROLES.map((r) => (
          <button type="button" key={r.id} className={`preset${value === r.id ? " on" : ""}`} onClick={() => onChange(r.id)} aria-pressed={value === r.id}>
            <r.icon size={22} /><span><b>{r.label}</b><small>{r.hint}</small></span>
          </button>
        ))}
      </div>
    </div>
  );
}

function PinFields({ pin, setPin, again, setAgain, label }: { pin: string; setPin: (v: string) => void; again: string; setAgain: (v: string) => void; label: string }) {
  return (
    <div className="grid2">
      <label>{label}<input type="password" inputMode="numeric" autoComplete="new-password" value={pin} onChange={(e) => setPin(digits(e.target.value))} placeholder="4 to 6 numbers" /></label>
      <label>Type it again<input type="password" inputMode="numeric" autoComplete="new-password" value={again} onChange={(e) => setAgain(digits(e.target.value))} /></label>
    </div>
  );
}

function AddDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState("");
  const [role, setRole] = useState("Waiter");
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const pinOk = pin.length >= 4 && pin === again;
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      await api("staff/", { body: { name, role, pin } });
      toast(`${name} added — they can log in now with their PIN`, "ok");
      void syncNow();
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Modal title="Add staff" onClose={onClose} wide>
      <form className="col" style={{ gap: 18 }} onSubmit={submit}>
        <label>Name<input autoFocus required value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Mary W." /></label>
        <RolePicker value={role} onChange={setRole} />
        <PinFields label="PIN for logging in" pin={pin} setPin={setPin} again={again} setAgain={setAgain} />
        {again.length >= 4 && pin !== again && <div className="bad small">The two PINs don't match.</div>}
        <div className="muted small">Tell {name.trim() || "them"} the PIN. They tap their name on the login screen and type it.</div>
        {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
        <div className="row"><span className="grow" />
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={busy || !name.trim() || !pinOk}>{busy ? "Saving…" : "Add staff"}</button>
        </div>
      </form>
    </Modal>
  );
}

function EditDialog({ m, onClose, onDone }: { m: Member; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(m.name);
  const [role, setRole] = useState(m.role);
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async (body: Record<string, unknown>, msg: string) => {
    setBusy(true); setErr("");
    try {
      await api(`staff/${m.id}/`, { method: "PATCH", body });
      toast(msg, "ok");
      void syncNow();
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const pinBad = pin.length > 0 && (pin.length < 4 || pin !== again);
  const changed = name.trim() !== m.name || role !== m.role || pin.length > 0;
  return (
    <Modal title={m.name} onClose={onClose} wide>
      <div className="col" style={{ gap: 18 }}>
        {!m.is_active ? (
          <div className="col" style={{ gap: 12 }}>
            <div>{m.name} is turned off and can't log in.</div>
            <button className="primary" disabled={busy} onClick={() => save({ is_active: true }, `${m.name} can log in again`)}>Turn back on</button>
          </div>
        ) : (
          <>
            {m.locked && (
              <div className="row" style={{ background: "var(--panel-2)", padding: 12, borderRadius: 12 }}>
                <Lock size={18} className="warn" /><span className="grow">Locked after too many wrong PINs.</span>
                <button disabled={busy} onClick={() => save({ unlock: true }, `${m.name} unlocked`)}>Unlock</button>
              </div>
            )}
            <label>Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
            <RolePicker value={role} onChange={setRole} />
            <PinFields label="New PIN (leave empty to keep)" pin={pin} setPin={setPin} again={again} setAgain={setAgain} />
            {pin.length > 0 && again.length >= 4 && pin !== again && <div className="bad small">The two PINs don't match.</div>}
            {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
            <div className="row wrap">
              <button className="danger" disabled={busy} onClick={() => save({ is_active: false }, `${m.name} turned off`)}>Turn off (left the job)</button>
              <span className="grow" />
              <button onClick={onClose}>Cancel</button>
              <button className="primary" disabled={busy || !changed || pinBad || !name.trim()}
                onClick={() => save({ name: name.trim(), role, ...(pin ? { pin } : {}) }, "Saved")}>{busy ? "Saving…" : "Save"}</button>
            </div>
            <div className="muted small">Turning someone off stops them logging in on every till. Their past sales stay in reports.</div>
          </>
        )}
        {!m.is_active && err && <div className="badge bad" role="alert">{err}</div>}
      </div>
    </Modal>
  );
}

export default function Staff() {
  const jwt = session.use((s) => s.jwt);
  const online = syncState.use((s) => s.hubReachable);
  const [list, setList] = useState<Member[] | null>(null);
  const [err, setErr] = useState("");
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Member | null>(null);
  const load = useCallback(() => api<Member[]>("staff/").then((l) => { setList(l); setErr(""); }).catch((e) => setErr(e.message)), []);
  useEffect(() => { if (jwt && online) void load(); }, [jwt, online, load]);

  if (!jwt || !online) return <Page><div className="panel">Managing staff needs a connection. Log out and back in once you are online.</div></Page>;
  const active = (list ?? []).filter((m) => m.is_active);
  const off = (list ?? []).filter((m) => !m.is_active);
  const row = (m: Member) => (
    <tr key={m.id} onClick={() => setEditing(m)} style={{ cursor: "pointer" }}>
      <td><div className="row" style={{ gap: 12 }}><span className="avatar">{initials(m.name)}</span>
        <div><div className="cell-main">{m.name}</div><div className="cell-sub"><span className="mobile-sm">{roleLabel(m.role)} · </span>{m.last_login ? `Last in ${new Date(m.last_login).toLocaleDateString()}` : "Not logged in yet"}</div></div></div></td>
      <td className="hide-sm">{roleLabel(m.role)}</td>
      <td>{!m.is_active ? <span className="badge">Off</span> : m.locked ? <span className="badge warn">Locked</span> : !m.has_pin ? <span className="badge warn">No PIN</span> : <span className="badge ok">Active</span>}</td>
      <td className="num hide-sm"><button className="ghost icon" aria-label={`Edit ${m.name}`}><Pencil size={17} /></button></td>
    </tr>
  );
  return (
    <Page>
      <PageHeader title="Staff" sub="Add waiters and storekeepers, reset a forgotten PIN, or turn off someone who left."
        actions={<button className="primary" onClick={() => setAdding(true)}><UserPlus size={18} />Add staff</button>} />
      {err && <div className="badge bad" style={{ padding: "8px 12px" }}>{err}</div>}
      <Card pad={false}>
        {list === null ? <div className="muted" style={{ padding: 20 }}>Loading…</div> : active.length ? (
          <table className="t"><thead><tr><th>Name</th><th className="hide-sm">Job</th><th>Status</th><th className="hide-sm" /></tr></thead>
            <tbody>{active.map(row)}</tbody></table>
        ) : <Empty icon={Users}>No staff yet — tap Add staff.</Empty>}
      </Card>
      {off.length > 0 && (
        <Card pad={false}>
          <div className="card-head"><h3 className="grow" style={{ display: "flex", gap: 8, alignItems: "center" }}><KeyRound size={18} />Turned off</h3></div>
          <table className="t"><tbody>{off.map(row)}</tbody></table>
        </Card>
      )}
      {adding && <AddDialog onClose={() => setAdding(false)} onDone={() => { setAdding(false); void load(); }} />}
      {editing && <EditDialog m={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); void load(); }} />}
    </Page>
  );
}
