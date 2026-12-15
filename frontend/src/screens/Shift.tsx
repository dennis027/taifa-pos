import { useLiveQuery } from "dexie-react-hooks";
import { useEffect, useState } from "react";
import { ArrowDownToLine, Banknote, Clock, Wallet } from "lucide-react";
import { PageHeader, Stat, Stats } from "../components/layout";
import { Modal, requestApproval } from "../components/ui";
import { api } from "../lib/api";
import { db, getMeta, nextCounter, type ShiftDoc } from "../lib/db";
import { emit } from "../lib/events";
import { cached, offlineNote, QUEUED, saveChange, updateCached } from "../lib/offline";
import { uuidv7 } from "../lib/ids";
import { amt, fromCents, ksh } from "../lib/money";
import { currentBusinessDay, openShiftFor } from "../lib/orders";
import { printHtml } from "../lib/receipt";
import { can, session, toast } from "../lib/store";

const DENOMS = [1000, 500, 200, 100, 50, 40, 20, 10, 5, 1];

function DenomCount({ value, onChange }: { value: Record<string, number>; onChange: (v: Record<string, number>) => void }) {
  return (
    <div className="grid2" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
      {DENOMS.map((d) => (
        <label key={d}>{d >= 50 ? `KSh ${d} notes` : `KSh ${d} coins`}
          <input inputMode="numeric" value={value[d] ?? ""} placeholder="0"
            onChange={(e) => onChange({ ...value, [d]: Number(e.target.value.replace(/\D/g, "")) || 0 })} />
        </label>
      ))}
    </div>
  );
}
const sumDenoms = (v: Record<string, number>) => Object.entries(v).reduce((s, [d, n]) => s + Number(d) * 100 * n, 0);

/** Expected cash on THIS device from local records (the hub recomputes authoritatively on close). */
function localExpected(shift: ShiftDoc) {
  const mv = shift.movements ?? [];
  const sales = mv.filter((m) => m.kind === "cash_sale").reduce((s, m) => s + m.amount, 0);
  const expenses = mv.filter((m) => m.kind === "expense").reduce((s, m) => s + m.amount, 0);
  const withdrawals = mv.filter((m) => m.kind === "withdrawal").reduce((s, m) => s + m.amount, 0);
  const payIns = mv.filter((m) => m.kind === "pay_in").reduce((s, m) => s + m.amount, 0);
  const float = Math.round(Number(shift.opening_float) * 100);
  return { float, sales, expenses, withdrawals, payIns, expected: float + sales + payIns - expenses - withdrawals };
}

export default function Shift() {
  const user = session.use((s) => s.user)!;
  const outbox = useLiveQuery(() => db.outbox.count(), []);
  const shift = useLiveQuery(() => openShiftFor(user.id), [user.id, outbox]);
  const [denoms, setDenoms] = useState<Record<string, number>>({});
  const [stage, setStage] = useState<"count" | "reconcile">("count");
  const [explanation, setExplanation] = useState("");
  const [cashOut, setCashOut] = useState<null | "withdrawal" | "expense" | "pay_in">(null);
  const [review, setReview] = useState(false);

  if (shift === undefined) {
    return (
      <div className="page"><div className="col" style={{ maxWidth: 820 }}>
        <PageHeader title="Start your day" sub="Count the change money in the drawer before you start selling." />
        <div className="col panel">
        <DenomCount value={denoms} onChange={setDenoms} />
        <div style={{ fontSize: "1.3em" }}>Change money: <b>{ksh(sumDenoms(denoms))}</b></div>
        <button className="primary big" onClick={async () => {
          const branch = await getMeta<Record<string, string> | null>("branch", null);
          const device = await getMeta<Record<string, string> | null>("device", null);
          const id = uuidv7();
          const day = await currentBusinessDay();
          const actorToken = await getMeta<string>(`eventToken:${user.id}`, "");
          if (!actorToken) { toast("Sign in online once on this device before recording offline actions", "bad"); return; }
          await emit([], async () => {
            const n = await nextCounter("shiftSeq");
            const number = `${branch?.code}-${device?.code}-S${String(n).padStart(4, "0")}`;
            const float = sumDenoms(denoms);
            await db.outbox.add({ device_seq: await nextCounter("deviceSeq"), event_id: uuidv7(), type: "shift.opened",
              occurred_at: new Date().toISOString(), actor_user_id: user.id, actor_token: actorToken, status: "pending", attempts: 0,
              payload: { shift_id: id, number, opening_float: fromCents(float), denominations: denoms } });
            await db.shifts.put({ id, number, cashier_id: user.id, status: "open", opened_at: new Date().toISOString(),
              opening_float: fromCents(float), business_day: day, movements: [] });
          });
          setDenoms({});
          toast("Shift opened", "ok");
        }}>Open cash drawer</button>
        {can("cash.review_shift") && <button onClick={() => setReview(true)}>Check closed drawers</button>}
        {review && <ShiftReview onClose={() => setReview(false)} />}
        </div>
      </div></div>
    );
  }

  const e = localExpected(shift);
  const counted = sumDenoms(denoms);
  const diff = counted - e.expected;
  return (
    <div className="page"><div className="col" style={{ maxWidth: 820 }}>
      <PageHeader title="My cash" sub={`Drawer opened ${new Date(shift.opened_at).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}`} />
      <Stats>
        <Stat icon={Wallet} tone="blue" label="Change money" value={amt(e.float)} />
        <Stat icon={Clock} tone="green" label="Open for" value={`${Math.floor((Date.now() - new Date(shift.opened_at).getTime()) / 3600000)} h ${Math.floor(((Date.now() - new Date(shift.opened_at).getTime()) / 60000) % 60)} m`} />
        <Stat icon={Banknote} tone="violet" label="Cash payments taken" value={(shift.movements ?? []).filter((m) => m.kind === "cash_sale").length} />
        <Stat icon={ArrowDownToLine} tone="amber" label="Drops & expenses" value={amt(e.expenses + e.withdrawals)} />
      </Stats>
      <div className="panel col">
        <h3>Drawer</h3>
        <div className="row wrap">
          <button onClick={() => setCashOut("withdrawal")}>Take cash out</button>
          <button onClick={() => setCashOut("expense")}>Pay for something</button>
          <button onClick={() => setCashOut("pay_in")}>Cash pay-in</button>
          {can("cash.review_shift") && <button onClick={() => setReview(true)}>Check closed drawers</button>}
        </div>
      </div>

      <div className="panel col">
        <h3>Close shift</h3>
        {stage === "count" ? (
          <>
            <p className="muted" style={{ margin: 0 }}><span className="badge info">Step 1 of 2</span> Blind count — count all cash in the drawer. The expected amount is shown after you submit the count.</p>
            <DenomCount value={denoms} onChange={setDenoms} />
            <div style={{ fontSize: "1.3em" }}>Counted: <b>{ksh(counted)}</b></div>
            <button className="primary big" onClick={() => setStage("reconcile")}>Submit count</button>
          </>
        ) : (
          <>
            <table className="t"><tbody>
              <tr><td>Change money</td><td className="num">{amt(e.float)}</td></tr>
              <tr><td>+ Cash sales</td><td className="num">{amt(e.sales)}</td></tr>
              <tr><td>+ Cash paid in</td><td className="num">{amt(e.payIns)}</td></tr>
              <tr><td>− Expenses from drawer</td><td className="num">({amt(e.expenses)})</td></tr>
              <tr><td>− Withdrawals / safe drops</td><td className="num">({amt(e.withdrawals)})</td></tr>
              <tr><td><b>Expected cash</b></td><td className="num"><b>{amt(e.expected)}</b></td></tr>
              <tr><td><b>Counted cash</b></td><td className="num"><b>{amt(counted)}</b></td></tr>
              <tr><td><b>Difference</b></td><td className={`num ${diff < 0 ? "bad" : diff > 0 ? "warn" : "ok"}`}><b>{diff < 0 ? "SHORT " : diff > 0 ? "OVER " : ""}{amt(diff)}</b></td></tr>
            </tbody></table>
            <p className="muted" style={{ margin: 0 }}>An administrator will check this.</p>
            {diff !== 0 && <label>Explain the difference (required)<textarea value={explanation} onChange={(ev) => setExplanation(ev.target.value)} /></label>}
            <div className="row">
              <button onClick={() => setStage("count")}>Recount</button>
              <button className="primary grow big" disabled={diff !== 0 && !explanation.trim()} onClick={async () => {
                const outstanding = await db.orders.where("shift_id").equals(shift.id)
                  .filter((o) => ["open", "partially_paid", "awaiting_verification"].includes(o.status)).count();
                if (outstanding) { toast(`${outstanding} unsettled order(s) on this shift — settle, verify or hand them over first`, "bad"); return; }
                await emit([{ type: "shift.closed", payload: { shift_id: shift.id, counted_cash: fromCents(counted), denominations: denoms,
                  explanation: explanation.trim(), device_expected_cash: fromCents(e.expected) } }], async () => {
                  await db.shifts.update(shift.id, { status: "closed" });
                });
                printHtml(zReport(shift, e, counted, explanation, user.name));
                setDenoms({}); setStage("count"); setExplanation("");
                toast("Cash drawer closed", "ok");
              }}>Close & print summary</button>
            </div>
          </>
        )}
      </div>
      {cashOut && <CashOut kind={cashOut} shift={shift} onClose={() => setCashOut(null)} />}
      {review && <ShiftReview onClose={() => setReview(false)} />}
    </div></div>
  );
}

function CashOut({ kind, shift, onClose }: { kind: "withdrawal" | "expense" | "pay_in"; shift: ShiftDoc; onClose: () => void }) {
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [category, setCategory] = useState("supplies");
  const title = { withdrawal: "Cash drop / withdrawal", expense: "Expense paid from drawer", pay_in: "Cash paid in" }[kind];
  const perm = kind === "withdrawal" ? "cash.withdrawal" : kind === "expense" ? "cash.expense" : null;
  return (
    <Modal title={title} onClose={onClose}>
      <label>Amount (KSh)<input autoFocus inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^\d.]/g, ""))} /></label>
      {kind === "expense" && (
        <label>Category<select value={category} onChange={(e) => setCategory(e.target.value)}>
          {["supplies", "transport", "repairs", "cleaning", "entertainment", "electricity", "water", "other"].map((c) => <option key={c}>{c}</option>)}
        </select></label>
      )}
      <label>Note<input value={note} onChange={(e) => setNote(e.target.value)} placeholder={kind === "withdrawal" ? "e.g. Safe drop to Grace" : "e.g. Ice from Naivas"} /></label>
      <button className="primary big" disabled={!Number(amount) || !note.trim()} onClick={async () => {
        let approvalId: string | null | undefined;
        if (perm && !can(perm)) {
          approvalId = await requestApproval(perm, `${title}: KSh ${amount}`, { type: "shift", id: shift.id });
          if (!approvalId) return;
        }
        const id = uuidv7();
        const cents = Math.round(Number(amount) * 100);
        await emit([{ type: "cash.movement", payload: { shift_id: shift.id, movement_id: id, kind, amount: fromCents(cents), note: note.trim(), category, approval_id: approvalId } }],
          async () => { const s = await db.shifts.get(shift.id); if (s) await db.shifts.put({ ...s, movements: [...(s.movements ?? []), { id, kind, amount: cents, note }] }); });
        toast(`${title} recorded`, "ok");
        onClose();
      }}>Record</button>
    </Modal>
  );
}

interface ShiftSummary {
  shift_id: string; number: string; cashier: string; status: string; expected_cash: string; counted_cash: string | null;
  difference: string | null; explanation: string; sales_total: string; voids: number; discounts: string; open_orders: number;
  payments: { method: string; status: string; amount: string }[];
}

function ShiftReview({ onClose }: { onClose: () => void }) {
  const [rows, setRows] = useState<ShiftSummary[] | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [err, setErr] = useState("");
  // Online: fresh list, saved on this device. Offline: the saved list; decisions are queued (lib/offline.ts).
  const load = () => cached<ShiftSummary[]>("shift-review", () => api<ShiftSummary[]>("cash/shifts/", { query: { status: "closed" } }))
    .then((r) => { setRows(r.data); setSavedAt(r.offline ? r.savedAt : null); }).catch((e) => setErr(e.message));
  useEffect(() => { void load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const decide = async (id: string, approve: boolean) => {
    const note = approve ? "" : prompt("Why is this shift returned to the waiter?") ?? "";
    const body = { approve, note: note || (approve ? "Approved" : "") };
    try {
      const how = await saveChange({
        online: () => api(`cash/shifts/${id}/review/`, { body }),
        event: { type: "shift.reviewed", payload: { shift_id: id, ...body } },
        apply: () => updateCached<ShiftSummary[]>("shift-review", (l) => l.filter((s) => s.shift_id !== id)),
      });
      const text = approve ? "Shift approved" : "Shift returned";
      toast(how === "saved" ? text : `${text}. ${QUEUED}`, how === "saved" ? "ok" : "warn");
      void load();
    } catch (e) { toast((e as Error).message, "bad"); }
  };
  return (
    <Modal title="Shifts awaiting review" onClose={onClose} wide>
      {err && <div className="bad">{err}</div>}
      {savedAt !== null && <div className="badge warn" style={{ whiteSpace: "normal", padding: "8px 12px" }}>{offlineNote(savedAt)}.</div>}
      {rows?.length === 0 && <div className="muted">Nothing to review.</div>}
      {rows?.map((s) => (
        <div key={s.shift_id} className="panel col">
          <div className="row wrap"><b className="grow">{s.number} · {s.cashier}</b>
            <span className={Number(s.difference) < 0 ? "bad" : Number(s.difference) > 0 ? "warn" : "ok"}>Difference KSh {s.difference}</span></div>
          <div className="muted">Expected {s.expected_cash} · counted {s.counted_cash} · sales {s.sales_total} · voids {s.voids} · discounts {s.discounts}</div>
          <div className="muted">{s.payments.map((p) => `${p.method}${p.status !== "confirmed" ? ` (${p.status})` : ""} ${p.amount}`).join(" · ")}</div>
          {s.explanation && <div>“{s.explanation}”</div>}
          <div className="row"><button className="danger" onClick={() => decide(s.shift_id, false)}>Return to waiter</button>
            <button className="primary" onClick={() => decide(s.shift_id, true)}>Approve</button></div>
        </div>
      ))}
    </Modal>
  );
}

function zReport(shift: ShiftDoc, e: ReturnType<typeof localExpected>, counted: number, explanation: string, cashier: string) {
  const r = (k: string, v: number) => `<tr><td>${k}</td><td style="text-align:right">${amt(v)}</td></tr>`;
  return `<!doctype html><html><head><meta charset="utf-8"><style>@page{size:80mm auto;margin:2mm}body{font:12px/1.4 monospace;width:76mm}table{width:100%}h1{font-size:15px;text-align:center}</style></head><body>
  <h1>Z-REPORT · SHIFT CLOSE</h1><div>${shift.number}<br>${cashier}<br>Opened ${new Date(shift.opened_at).toLocaleString()}<br>Closed ${new Date().toLocaleString()}</div><hr>
  <table>${r("Opening float", e.float)}${r("Cash sales", e.sales)}${r("Paid in", e.payIns)}${r("Expenses", -e.expenses)}${r("Withdrawals", -e.withdrawals)}
  ${r("EXPECTED", e.expected)}${r("COUNTED", counted)}${r("DIFFERENCE", counted - e.expected)}</table><hr>
  ${explanation ? `<div>Explanation: ${explanation.replace(/</g, "&lt;")}</div>` : ""}<br><div>Staff sign: __________</div><br><div>Admin sign: __________</div></body></html>`;
}
