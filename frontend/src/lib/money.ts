/** Money is held as integer cents on the client; the server uses Decimal strings. */
export const toCents = (v: string | number | null | undefined): number => {
  if (v === null || v === undefined || v === "") return 0;
  return Math.round(Number(v) * 100);
};
export const fromCents = (c: number): string => (c / 100).toFixed(2);
const fmt = new Intl.NumberFormat("en-KE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const ksh = (c: number): string => `KSh ${fmt.format(c / 100)}`;
export const amt = (c: number): string => fmt.format(c / 100);
export const qtyStr = (q: number): string => (Number.isInteger(q) ? String(q) : q.toFixed(4).replace(/0+$/, "").replace(/\.$/, ""));
