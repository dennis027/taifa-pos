import type { Product } from "../lib/db";

/** Enter a quantity in any packaging unit of the product; reports base units. */
export function UnitSelect({ product, unit, onUnit }: { product: Product; unit: string; onUnit: (u: string) => void }) {
  return (
    <select style={{ width: "auto" }} value={unit} onChange={(e) => onUnit(e.target.value)}>
      <option value="">{product.base_unit}</option>
      {product.packagings.map((p) => <option key={p.id} value={String(p.id)}>{p.unit} ({Number(p.qty)} {product.base_unit})</option>)}
    </select>
  );
}
export function toBase(product: Product, qty: number, unit: string): number {
  const pk = product.packagings.find((p) => String(p.id) === unit);
  return pk ? qty * Number(pk.qty) : qty;
}
