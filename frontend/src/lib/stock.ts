import { db, getMeta, type OutboxEvent, type Product } from "./db";

/**
 * Honest stock figures for the POS:
 *   confirmed  = balance from the hub at the last pull
 *   pending    = this device's unsynced movements (sales, voids, wastage, receipts)
 *   available  = confirmed + pending (what this device believes is on hand)
 */
export interface StockView {
  confirmed: number;
  pending: number;
  available: number;
}

export async function defaultLocationId(): Promise<string | null> {
  const device = await getMeta<Record<string, string | null> | null>("device", null);
  return device?.default_location_id ?? null;
}

export async function stockViews(): Promise<Map<string, StockView>> {
  const [products, balances, events, defLoc] = await Promise.all([
    db.products.toArray(), db.balances.toArray(), db.outbox.where("status").equals("pending").toArray(), defaultLocationId(),
  ]);
  const byId = new Map(products.map((p) => [p.id, p]));
  const key = (loc: string | null, pid: string) => `${loc}|${pid}`;
  const views = new Map<string, StockView>();
  const view = (k: string) => {
    let v = views.get(k);
    if (!v) views.set(k, (v = { confirmed: 0, pending: 0, available: 0 }));
    return v;
  };
  for (const b of balances) view(key(b.location_id, b.product_id)).confirmed = Number(b.qty);
  const locOf = (p: Product | undefined) => p?.sale_location_id ?? defLoc;
  const apply = (pid: string, baseQty: number, loc?: string | null) => {
    const p = byId.get(pid);
    if (!p) return;
    if (p.kind === "menu_item" && p.recipe) {
      for (const ing of p.recipe.ingredients) view(key(loc ?? locOf(p), ing.product_id)).pending += Number(ing.qty) * baseQty;
    } else if (p.kind === "stock_item" || p.kind === "ingredient") {
      view(key(loc ?? locOf(p), pid)).pending += baseQty;
    }
  };
  for (const e of events as OutboxEvent[]) {
    const pl = e.payload as Record<string, unknown>;
    if (e.type === "order.line_added") apply(String(pl.product_id), -Number(pl.base_qty ?? 0));
    else if (e.type === "order.line_qty_changed") apply(String(pl.product_id), -Number(pl.base_delta ?? 0));
    else if (e.type === "order.line_voided") apply(String(pl.product_id), Number(pl.base_qty ?? 0));
    else if (e.type === "stock.level_set") view(key(String(pl.location_id), String(pl.product_id))).pending += Number(pl.base_delta ?? 0);
    else if (e.type === "catalog.item_created" && Number(pl.opening_qty)) {
      view(key(String(pl.location_id), String(pl.product_id))).pending += Number(pl.opening_qty);
    } else if (e.type === "wastage.recorded" || e.type === "grn.posted") {
      const sign = e.type === "grn.posted" ? 1 : -1;
      for (const l of (pl.lines as { product_id: string; qty_base?: number; qty: string }[]) ?? []) {
        const v = view(key(String(pl.location_id), l.product_id));
        v.pending += sign * Number(l.qty_base ?? l.qty);
      }
    }
  }
  for (const v of views.values()) v.available = v.confirmed + v.pending;
  return views;
}

/** Display e.g. 312 btl with crate=24 → "13 crate"; 4830 ml with btl=750 → "6 btl + 330 ml". */
const WORDS: Record<string, [string, string]> = {
  btl: ["bottle", "bottles"], crate: ["crate", "crates"], carton: ["carton", "cartons"], pc: ["piece", "pieces"],
  pack: ["pack", "packs"], plate: ["plate", "plates"],
};
/** "7 crates", "1 bottle", "90 ml" */
export const unitWord = (unit: string, n: number) => (WORDS[unit] ? WORDS[unit][Math.abs(n) === 1 ? 0 : 1] : unit);

export function describeQty(p: Product, qty: number): string {
  const packs = p.packagings.filter((k) => k.is_count_unit && Number(k.qty) > 1);
  const base = p.base_unit;
  const round = (n: number) => Math.round(n * 100) / 100;
  if (!packs.length || qty < 0) return `${round(qty)} ${unitWord(base, round(qty))}`;
  const pack = packs.reduce((a, b) => (Number(a.qty) > Number(b.qty) ? a : b));
  const size = Number(pack.qty);
  const whole = Math.floor(qty / size);
  const rest = round(qty - whole * size);
  const parts: string[] = [];
  if (whole) parts.push(`${whole} ${unitWord(pack.unit, whole)}`);
  if (rest || !parts.length) parts.push(`${rest} ${unitWord(base, rest)}`);
  return parts.join(" + ");
}

/** For a sellable product: how many of the default serving the device believes it can sell. */
export function servingsAvailable(p: Product, views: Map<string, StockView>, defLoc: string | null): number | null {
  const loc = p.sale_location_id ?? defLoc;
  const serving = p.servings.find((s) => s.is_default) ?? p.servings[0];
  if (!serving) return null;
  const per = Number(serving.qty);
  if (p.kind === "menu_item") {
    if (!p.recipe) return null;
    let min = Infinity;
    for (const ing of p.recipe.ingredients) {
      const v = views.get(`${loc}|${ing.product_id}`)?.available ?? 0;
      min = Math.min(min, Math.floor(v / (Number(ing.qty) * per)));
    }
    return min === Infinity ? null : min;
  }
  if (p.kind !== "stock_item") return null;
  return Math.floor((views.get(`${loc}|${p.id}`)?.available ?? 0) / per);
}
