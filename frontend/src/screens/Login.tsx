import { useLiveQuery } from "dexie-react-hooks";
import { Wifi, WifiOff } from "lucide-react";
import { useState } from "react";
import { AuthLayout } from "../components/AuthLayout";
import { PinPad } from "../components/ui";
import { loginWithPin } from "../lib/auth";
import { db, getMeta } from "../lib/db";
import { syncState, toast } from "../lib/store";

export default function Login() {
  const users = useLiveQuery(() => db.users.toArray(), []) ?? [];
  const branch = useLiveQuery(() => getMeta<Record<string, string> | null>("branch", null), []);
  const online = syncState.use((s) => s.hubReachable);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const staff = users.filter((u) => u.is_active && u.has_pin && Object.keys(u.permissions).length).sort((a, b) => a.name.localeCompare(b.name));

  const submit = async (pin: string) => {
    setBusy(true); setErr("");
    try {
      if ((await loginWithPin(pin, staff)) === "offline") toast("Logged in offline", "warn");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout>
      <div className="col" style={{ width: "min(380px, 100%)", gap: 20 }}>
        <div>
          <h1>Sign in</h1>
          <div className="muted">Enter your 4–6 digit PIN. No name selection needed.</div>
          <div className="row" style={{ marginTop: 8, gap: 10 }}>
            <span className="muted">{branch?.name}</span>
            <span className={`badge ${online ? "ok" : "warn"}`}>{online ? <><Wifi size={13} /> Online</> : <><WifiOff size={13} /> Offline</>}</span>
          </div>
        </div>
        {import.meta.env.VITE_DEMO_PINS && <div className="muted small">Demo PINs: {import.meta.env.VITE_DEMO_PINS}</div>}
        {!online && <div className="muted small">Offline: sign in with a PIN used on this device within the last 7 days.</div>}
        <div className="card card-pad col">
          <PinPad onSubmit={submit} busy={busy} />
          {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
        </div>
      </div>
    </AuthLayout>
  );
}
