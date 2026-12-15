import { db, nextCounter, type OutboxEvent } from "./db";
import { uuidv7 } from "./ids";
import { session } from "./store";

export interface NewEvent {
  type: string;
  payload: Record<string, unknown>;
  actorId?: string;
}

let onEmitted: (() => void) | null = null;
export function setEmitListener(fn: () => void) {
  onEmitted = fn;
}

/**
 * Append events to the outbox AND update the local projection in ONE IndexedDB transaction:
 * either the UI change and its pending sync events are both saved, or neither is.
 */
export async function emit(events: NewEvent[], apply?: () => Promise<void>): Promise<OutboxEvent[]> {
  const user = session.get().user;
  const out: OutboxEvent[] = [];
  await db.transaction("rw", [db.outbox, db.meta, db.orders, db.shifts, db.receipts, db.products, db.categories, db.users, db.verifiers], async () => {
    for (const e of events) {
      const actor = e.actorId ?? user?.id;
      if (!actor) throw new Error("No user is logged in");
      const actorToken = await db.meta.get(`eventToken:${actor}`);
      if (!actorToken?.value) throw new Error("Sign in online once on this device before recording offline actions");
      const seq = await nextCounter("deviceSeq");
      const ev: OutboxEvent = {
        device_seq: seq,
        event_id: uuidv7(),
        type: e.type,
        occurred_at: new Date().toISOString(),
        actor_user_id: actor,
        actor_token: String(actorToken.value),
        payload: e.payload,
        status: "pending",
        attempts: 0,
      };
      await db.outbox.add(ev);
      out.push(ev);
    }
    if (apply) await apply();
  });
  onEmitted?.();
  return out;
}
