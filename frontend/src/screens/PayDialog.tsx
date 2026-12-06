import { useEffect, useMemo, useState } from "react";
import { Keypad, Modal } from "../components/ui";
import { api, NetworkError } from "../lib/api";
import { db, getMeta, type OrderDoc, type PaymentDoc } from "../lib/db";
import { amt, ksh } from "../lib/money";
import { addPayment, totals } from "../lib/orders";
import { syncState, toast } from "../lib/store";

type Method = PaymentDoc["method"];

/** Ways to pay offered at the till. Card and bank are still understood everywhere else; add them back here to offer them. */
const PAY_METHODS: Method[] = ["cash", "mpesa"];

export default function PayDialog({ order, onClose, onPaid }: { order: OrderDoc; onClose: () => void; onPaid: (o: OrderDoc) => void }) {
  const t = totals(order);
  const due = Math.max(t.total - t.paid - t.pending, 0);
  const [method, setMethod] = useState<Method>("cash");
  const [amount, setAmount] = useState(String(due / 100));
  const [tendered, setTendered] = useState("");
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);
  const online = syncState.use((s) => s.hubReachable);
  const till = useMemo(() => getMeta<Record<string, string> | null>("branch", null), []);
  const [tillNo, setTillNo] = useState("");
  useEffect(() => { void till.then((b) => setTillNo(b?.mpesa_till ?? "")); }, [till]);

  const amountC = Math.round(Number(amount || 0) * 100);
  const tenderedC = tendered ? Math.round(Number(tendered) * 100) : amountC;
  const change = method === "cash" ? Math.max(tenderedC - amountC, 0) : 0;
  const valid = amountC > 0 && amountC <= due && (method !== "cash" || tenderedC >= amountC) && (method === "cash" || method === "mpesa" || reference.trim());

  const pay = async (status: PaymentDoc["status"], ref = reference.trim()) => {
    setBusy(true);
    try {
      const next = await addPayment(order, { method, amount: amountC, tendered: method === "cash" ? tenderedC : amountC, change_given: change, status, reference: ref });
      onPaid(next);
    } catch (e) {
      toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
    }
  };

  const quick = [due, ...[50000, 100000, 200000, 500000].filter((c) => c > due)].slice(0, 4);
  const onKey = (k: string) => {
    const set = method === "cash" ? setTendered : setAmount;
    set((v) => (k === "⌫" ? v.slice(0, -1) : (v + k).replace(/^0+(\d)/, "$1")));
  };

  return (
    <Modal title={`Pay order #${order.short_no} — ${ksh(t.total)}`} onClose={onClose} wide>
      <div className="seg">
        {PAY_METHODS.map((m) => (
          <button key={m} className={`big${method === m ? " on" : ""}`} onClick={() => { setMethod(m); setReference(""); setTendered(""); }}>
            {{ cash: "Cash", mpesa: "M-Pesa", card: "Card", bank: "Bank" }[m]}
          </button>
        ))}
      </div>
      <div className="grid2">
        <div className="col">
          <label>Amount to apply (balance {amt(due)})
            <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^\d.]/g, ""))} />
          </label>
          {method === "cash" && (
            <>
              <label>Cash received<input inputMode="decimal" value={tendered} placeholder={amt(amountC)} onChange={(e) => setTendered(e.target.value.replace(/[^\d.]/g, ""))} /></label>
              <div className="seg">{quick.map((c) => <button key={c} onClick={() => setTendered(String(c / 100))}>{c === due ? "Exact" : amt(c)}</button>)}</div>
              <div style={{ fontSize: "1.3em" }}>Change: <b>{ksh(change)}</b></div>
            </>
          )}
          {(method === "card" || method === "bank") && (
            <label>{method === "card" ? "Card terminal approval code" : "Bank reference"}<input value={reference} onChange={(e) => setReference(e.target.value)} /></label>
          )}
          {method === "mpesa" && <MpesaPanel order={order} amountC={amountC} online={online} tillNo={tillNo} busy={busy}
            onConfirmed={(ref) => void pay("confirmed", ref)} onManual={(ref) => void pay("unverified", ref)} onPending={(ref) => void pay("pending", ref)} />}
          {t.paid + t.pending > 0 && (
            <div className="muted">Already on this order: {order.payments.filter((p) => p.status !== "failed").map((p) => `${p.method} ${amt(p.amount)}${p.status !== "confirmed" ? " (unverified)" : ""}`).join(", ")}</div>
          )}
        </div>
        {method !== "mpesa" && <Keypad onKey={onKey} />}
      </div>
      {method !== "mpesa" && (
        <button className="primary big" disabled={!valid || busy} onClick={() => void pay("confirmed")}>
          {amountC < due ? `Take part-payment ${ksh(amountC)}` : `Confirm ${ksh(amountC)}`}
        </button>
      )}
    </Modal>
  );
}

function MpesaPanel({ order, amountC, online, tillNo, busy, onConfirmed, onManual, onPending }: {
  order: OrderDoc; amountC: number; online: boolean; tillNo: string; busy: boolean;
  onConfirmed: (ref: string) => void; onManual: (ref: string) => void; onPending: (ref: string) => void;
}) {
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [stk, setStk] = useState<{ id: string; status: string; seconds: number } | null>(null);
  const [pool, setPool] = useState<{ receipt: string; amount: string; phone: string; name: string; time: string }[]>([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!online) return;
    api<typeof pool>("payments/mpesa/unmatched/", { auth: "device" }).then(setPool).catch(() => setPool([]));
  }, [online]);

  useEffect(() => {
    if (!stk || stk.status !== "pending") return;
    const t = setTimeout(async () => {
      try {
        const r = await api<{ status: string; receipt: string | null; result_desc: string }>(`payments/mpesa/status/${stk.id}/`, { auth: "device" });
        if (r.status === "confirmed" && r.receipt) { setStk({ ...stk, status: "confirmed" }); onConfirmed(stk.id); return; }
        if (r.status === "failed") { setStk({ ...stk, status: "failed" }); setErr(r.result_desc || "Customer cancelled or payment failed"); return; }
      } catch { /* keep polling */ }
      if (stk.seconds >= 90) { setStk({ ...stk, status: "timeout" }); return; }
      setStk({ ...stk, seconds: stk.seconds + 3 });
    }, 3000);
    return () => clearTimeout(t);
  }, [stk, onConfirmed]);

  const sendStk = async () => {
    setErr("");
    try {
      const r = await api<{ checkout_request_id: string }>("payments/mpesa/stk/", { body: { phone, amount: amountC / 100, account_reference: order.number.slice(-12) }, auth: "device" });
      setStk({ id: r.checkout_request_id, status: "pending", seconds: 0 });
    } catch (e) {
      setErr(e instanceof NetworkError ? "No connection — use ‘Paid to till’ below" : (e as Error).message);
    }
  };

  const codeOk = /^[A-Z0-9]{10}$/.test(code);
  return (
    <div className="col">
      <div className="panel col">
        <b>STK Push (customer enters PIN on phone)</b>
        {online ? (
          <>
            <div className="row"><input inputMode="tel" placeholder="07XX XXX XXX" value={phone} onChange={(e) => setPhone(e.target.value)} />
              <button className="primary" disabled={phone.length < 9 || !!stk && stk.status === "pending" || amountC <= 0} onClick={sendStk}>Send</button></div>
            {stk?.status === "pending" && <div className="warn">⏳ Waiting for customer PIN… {stk.seconds}s</div>}
            {stk?.status === "timeout" && (
              <div className="col"><div className="warn">No answer yet. Record as pending — it confirms automatically when M-Pesa replies.</div>
                <button disabled={busy} onClick={() => onPending(stk.id)}>Record as pending</button></div>
            )}
          </>
        ) : <div className="muted">Unavailable offline.</div>}
      </div>
      <div className="panel col">
        <b>Paid to till {tillNo && <span className="muted">(Till {tillNo})</span>}</b>
        {pool.length > 0 && (
          <div className="col">
            <span className="muted">Recent unmatched M-Pesa payments:</span>
            {pool.slice(0, 6).map((p) => (
              <button key={p.receipt} onClick={() => setCode(p.receipt)} className={code === p.receipt ? "primary" : ""}>
                {p.receipt} · {amt(Math.round(Number(p.amount) * 100))} · {p.name || p.phone} · {new Date(p.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </button>
            ))}
          </div>
        )}
        <input placeholder="M-Pesa code e.g. RKL7X2ABCD" value={code} onChange={(e) => setCode(e.target.value.toUpperCase().replace(/\s/g, ""))} />
        <div className="muted" style={{ fontSize: ".85em" }}>A typed code stays <b>unverified</b> until Safaricom's confirmation is matched — it is not counted as paid until then.</div>
        <button disabled={!codeOk || busy || amountC <= 0} onClick={() => onManual(code)}>Record M-Pesa {amt(amountC)}</button>
      </div>
      {err && <div className="bad" role="alert">{err}</div>}
      <DbHint />
    </div>
  );
}

function DbHint() {
  const [n, setN] = useState(0);
  useEffect(() => { void db.outbox.where("status").equals("pending").count().then(setN); }, []);
  return n ? <div className="muted" style={{ fontSize: ".8em" }}>{n} change(s) waiting to sync.</div> : null;
}
