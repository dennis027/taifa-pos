import { useEffect, useState, type ReactNode } from "react";
import { db, type User } from "../lib/db";
import { verifyApprover } from "../lib/auth";
import { approvalEvent } from "../lib/orders";
import { createStore, session, toasts } from "../lib/store";

export function Modal({ title, children, onClose, wide }: { title: string; children: ReactNode; onClose?: () => void; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <div className={`modal${wide ? " wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="row">
          <h2 className="grow">{title}</h2>
          {onClose && <button className="ghost" onClick={onClose} aria-label="Close">✕</button>}
        </div>
        {children}
      </div>
    </div>
  );
}

export function Keypad({ onKey, extra = "00" }: { onKey: (k: string) => void; extra?: string }) {
  const keys = ["7", "8", "9", "4", "5", "6", "1", "2", "3", extra, "0", "⌫"];
  return (
    <div className="keypad">
      {keys.map((k) => (
        <button key={k} type="button" onClick={() => onKey(k)}>{k}</button>
      ))}
    </div>
  );
}

export function PinPad({ onSubmit, busy }: { onSubmit: (pin: string) => void; busy?: boolean }) {
  const [pin, setPin] = useState("");
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (/^\d$/.test(e.key)) setPin((p) => (p.length < 6 ? p + e.key : p));
      else if (e.key === "Backspace") setPin((p) => p.slice(0, -1));
      else if (e.key === "Enter") setPin((p) => { if (p.length >= 4) onSubmit(p); return ""; });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onSubmit]);
  return (
    <div className="col">
      <div className="pin-dots" aria-label={`${pin.length} digits entered`}>{"●".repeat(pin.length) || <span className="muted">Enter PIN</span>}</div>
      <Keypad extra="C" onKey={(k) => setPin((p) => (k === "⌫" ? p.slice(0, -1) : k === "C" ? "" : p.length < 6 ? p + k : p))} />
      <button className="primary big" disabled={pin.length < 4 || busy} onClick={() => { onSubmit(pin); setPin(""); }}>
        {busy ? "Checking…" : "OK"}
      </button>
    </div>
  );
}

export function Toasts() {
  const items = toasts.use((s) => s.items);
  return (
    <div className="toasts" aria-live="polite">
      {items.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.text}</div>)}
    </div>
  );
}

/* ---------- Manager approval (verified and issued by the hub) ---------- */

interface ApprovalRequest {
  permission: string;
  action: string;
  subject: { type: string; id: string };
  resolve: (approvalId: string | null) => void;
}
const approvalStore = createStore<{ req: ApprovalRequest | null }>({ req: null });

/** Ask for a manager override. Resolves to a server-issued approval id or null. */
export function requestApproval(permission: string, action: string, subject: { type: string; id: string }): Promise<string | null> {
  return new Promise((resolve) => approvalStore.set({ req: { permission, action, subject, resolve } }));
}

export function ApprovalHost() {
  const req = approvalStore.use((s) => s.req);
  const [managers, setManagers] = useState<User[]>([]);
  const [who, setWho] = useState<User | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!req) return;
    setWho(null); setReason(""); setErr("");
    const me = session.get().user?.id;
    void db.users.toArray().then((us) => setManagers(us.filter((u) => u.is_active && u.id !== me && req.permission in u.permissions)));
  }, [req]);
  if (!req) return null;
  const close = (id: string | null) => { req.resolve(id); approvalStore.set({ req: null }); };
  const submit = async (pin: string) => {
    if (!who) return;
    if (!reason.trim()) { setErr("Enter a reason"); return; }
    setBusy(true); setErr("");
    try {
      const approvalId = await verifyApprover(who, pin, req.permission, reason.trim(), req.subject);
      if (!approvalId) { setErr(`${who.name} does not have permission to approve this`); return; }
      close(await approvalEvent(approvalId, req.permission, who.id, reason.trim(), req.subject));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="🔒 Admin approval required" onClose={() => close(null)}>
      <div><b>{req.action}</b><div className="muted">Requires permission “{req.permission}”</div></div>
      <label>Reason<input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. customer changed mind" autoFocus /></label>
      {!managers.length && <div className="warn">No other user on this device can approve this. The manager must be available to verify their PIN with the hub.</div>}
      <div className="muted small">Manager overrides require a live connection.</div>
      <div className="seg">
        {managers.map((m) => <button key={m.id} className={who?.id === m.id ? "on" : ""} onClick={() => setWho(m)}>{m.name}</button>)}
      </div>
      {who && <PinPad onSubmit={submit} busy={busy} />}
      {err && <div className="bad" role="alert">{err}</div>}
    </Modal>
  );
}

export function Confirm({ text, onYes, onNo, yes = "Yes" }: { text: string; onYes: () => void; onNo: () => void; yes?: string }) {
  return (
    <Modal title="Confirm" onClose={onNo}>
      <div>{text}</div>
      <div className="row"><button className="grow" onClick={onNo}>Cancel</button><button className="primary grow" onClick={onYes}>{yes}</button></div>
    </Modal>
  );
}

export function Prompt({ title, label, onDone, initial = "", placeholder }: { title: string; label: string; onDone: (v: string | null) => void; initial?: string; placeholder?: string }) {
  const [v, setV] = useState(initial);
  return (
    <Modal title={title} onClose={() => onDone(null)}>
      <form className="col" onSubmit={(e) => { e.preventDefault(); onDone(v); }}>
        <label>{label}<input autoFocus value={v} onChange={(e) => setV(e.target.value)} placeholder={placeholder} /></label>
        <div className="row"><button type="button" className="grow" onClick={() => onDone(null)}>Cancel</button><button className="primary grow">OK</button></div>
      </form>
    </Modal>
  );
}
