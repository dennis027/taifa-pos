import { useLiveQuery } from "dexie-react-hooks";
import { ArrowLeft, Wifi, WifiOff } from "lucide-react";
import { useState } from "react";
import { AuthLayout } from "../components/AuthLayout";
import { initials } from "../components/layout";
import { PinPad } from "../components/ui";
import { loginWithPin } from "../lib/auth";
import { db, getMeta, type User } from "../lib/db";
import { syncState, toast } from "../lib/store";

const role = (u: User) => {
  const p = u.permissions;
  if ("admin.users" in p) return "Administrator";
  if ("cash.review_shift" in p && "catalog.manage" in p) return "Manager";
  if ("reports.view" in p) return "Accountant";
  if ("inventory.receive" in p) return "Storekeeper";
  if ("sales.take_payment" in p && "inventory.count" in p) return "Bar attendant";
  if ("sales.take_payment" in p) return "Cashier";
  if ("pos.access" in p) return "Waiter";
  return "Staff";
};

export default function Login() {
  const users = useLiveQuery(() => db.users.toArray(), []) ?? [];
  const branch = useLiveQuery(() => getMeta<Record<string, string> | null>("branch", null), []);
  const online = syncState.use((s) => s.hubReachable);
  const [who, setWho] = useState<User | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const staff = users.filter((u) => u.is_active && u.has_pin && Object.keys(u.permissions).length).sort((a, b) => a.name.localeCompare(b.name));

  const submit = async (pin: string) => {
    if (!who) return;
    setBusy(true); setErr("");
    try {
      if ((await loginWithPin(who, pin)) === "offline") toast("Logged in offline", "warn");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout>
      <div className="col" style={{ width: "min(620px, 100%)", gap: 20 }}>
        <div>
          <h1>{who ? `Welcome, ${who.name.replace(/\s*\(.*\)/, "")}` : "Who's working?"}</h1>
          <div className="row" style={{ marginTop: 8, gap: 10 }}>
            <span className="muted">{branch?.name}</span>
            <span className={`badge ${online ? "ok" : "warn"}`}>{online ? <><Wifi size={13} /> Connected to hub</> : <><WifiOff size={13} /> Offline</>}</span>
          </div>
        </div>
        {!who ? (
          <>
            <div className="users">
              {staff.map((u) => (
                <button key={u.id} className="user-tile" onClick={() => { setWho(u); setErr(""); }}>
                  <span className="avatar soft" style={{ width: 42, height: 42 }}>{initials(u.name)}</span>
                  <span><div style={{ fontWeight: 600 }}>{u.name.replace(/\s*\(.*\)/, "")}</div><div className="muted small">{role(u)}</div></span>
                </button>
              ))}
            </div>
            {!staff.length && <div className="muted">No staff downloaded yet. Connect to the hub and wait for sync.</div>}
            {!online && <div className="muted small">Offline: only staff who have logged in on this device in the last 7 days can sign in.</div>}
          </>
        ) : (
          <div className="card card-pad col" style={{ width: "min(380px, 100%)" }}>
            <div className="row">
              <span className="avatar" style={{ width: 42, height: 42 }}>{initials(who.name)}</span>
              <div className="grow"><div style={{ fontWeight: 600 }}>{who.name}</div><div className="muted small">{role(who)}</div></div>
              <button className="ghost icon" onClick={() => setWho(null)} aria-label="Back"><ArrowLeft size={19} /></button>
            </div>
            <PinPad onSubmit={submit} busy={busy} />
            {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
          </div>
        )}
      </div>
    </AuthLayout>
  );
}
