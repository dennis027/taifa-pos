import { Search as SearchIcon, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

export const initials = (name: string) =>
  name.replace(/\(.*?\)/g, "").trim().split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() ?? "").join("") || "?";

export function Page({ children }: { children: ReactNode }) {
  return <div className="page"><div className="page-inner">{children}</div></div>;
}

export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {sub && <div className="sub">{sub}</div>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

type Tone = "blue" | "green" | "violet" | "pink" | "amber" | "slate";
export function Stat({ icon: Icon, tone = "blue", label, value, extra }: { icon: LucideIcon; tone?: Tone; label: string; value: ReactNode; extra?: ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-icon" style={{ background: `var(--ic-${tone})` }}><Icon size={22} strokeWidth={2.2} /></div>
      <div style={{ minWidth: 0 }}>
        <div className="k">{label}</div>
        <div className="v">{value}{extra && <small>{extra}</small>}</div>
      </div>
    </div>
  );
}

export function Stats({ children }: { children: ReactNode }) {
  return <div className="stats">{children}</div>;
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { id: T; label: string; count?: number }[] }) {
  return (
    <div className="tabs" role="tablist">
      {items.map((i) => (
        <button key={i.id} role="tab" aria-selected={value === i.id} className={value === i.id ? "on" : ""} onClick={() => onChange(i.id)}>
          {i.label}{i.count !== undefined && <span className="count">{i.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function SearchBox({ value, onChange, placeholder = "Search" }: { value: string; onChange: (v: string) => void; placeholder?: string }) {
  return (
    <div className="search">
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
      <SearchIcon size={18} />
    </div>
  );
}

export function Card({ title, actions, children, pad = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; pad?: boolean }) {
  return (
    <section className="card">
      {(title || actions) && <div className="card-head"><h3 className="grow">{title}</h3>{actions}</div>}
      {pad ? <div className="card-body">{children}</div> : children}
    </section>
  );
}

export function Empty({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return <div className="empty"><Icon size={36} strokeWidth={1.6} /><div>{children}</div></div>;
}
