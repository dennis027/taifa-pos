import { MonitorSmartphone } from "lucide-react";
import { useState } from "react";
import { AuthLayout } from "../components/AuthLayout";
import { api } from "../lib/api";
import { setMeta } from "../lib/db";
import { syncNow } from "../lib/sync";

/** Demo builds (VITE_DEMO=true) offer to register without a code; the server must allow it (DEMO_DEVICE_SIGNUP). */
const DEMO = import.meta.env.VITE_DEMO === "true";

/** One-time device registration with a code issued by a manager in the back-office. */
export default function Setup() {
  // On the branch hub the API is on this same origin; the GitHub Pages build points at the Render API.
  const [server, setServer] = useState<string>(import.meta.env.VITE_API_BASE || window.location.origin);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const register = async (path: string, body: object) => {
    setBusy(true); setErr("");
    try {
      const base = server.replace(/\/$/, "");
      // A sleeping free-tier server can take up to a minute to wake up.
      const res = await api<{ device_token: string }>(path, { body, auth: "none", base, timeoutMs: 90000 });
      await setMeta("serverUrl", base);
      await setMeta("lastPull", "");
      await setMeta("deviceToken", res.device_token);
      await syncNow();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    void register("devices/register/", { code: code.trim() });
  };
  return (
    <AuthLayout>
      <form className="card card-pad col" style={{ width: "min(440px, 100%)", gap: 18 }} onSubmit={submit}>
        <div className="stat-icon" style={{ background: "var(--ic-blue)" }}><MonitorSmartphone size={22} /></div>
        <div>
          <h1>Register this device</h1>
          <div className="muted" style={{ marginTop: 6 }}>An administrator issues a code in the back-office under <b>Devices → Issue registration code</b>.</div>
        </div>
        <label>Server address<input value={server} onChange={(e) => setServer(e.target.value)} inputMode="url" /></label>
        <label>Registration code
          <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} autoFocus placeholder="e.g. QSKYK8SS"
            style={{ letterSpacing: ".15em", fontWeight: 600 }} />
        </label>
        {err && <div className="badge bad" role="alert" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{err}</div>}
        <button className="primary big" disabled={!code || busy}>{busy ? "Registering…" : "Register device"}</button>
        {DEMO && (
          <button type="button" className="big" disabled={busy} onClick={() => void register("devices/demo/", {})}>
            {busy ? "Starting the demo… (up to a minute)" : "No code? Try the demo"}
          </button>
        )}
      </form>
    </AuthLayout>
  );
}
