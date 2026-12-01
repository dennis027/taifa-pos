/**
 * Small, dependency-free SVG charts (work offline, follow the app theme).
 * Marks: 2px lines, ≤24px bars with 4px rounded data-ends, 10% area wash,
 * recessive 1px grid, values in text tokens, hover tooltips on every chart.
 */
import { useEffect, useRef, useState, type ReactNode } from "react";

const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
export const seriesColor = (slot: number) => SERIES[slot % SERIES.length];

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(200, Math.floor(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

/** Clean axis ticks: 0, 1,000, 2,000 … (compact as 10K when the axis reaches 10,000). */
function niceTicks(max: number, count = 4): number[] {
  if (max <= 0) return [0, 1];
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const top = Math.ceil(max / step) * step;
  return Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
}
export const compact = (n: number) =>
  n >= 1_000_000 ? `${+(n / 1_000_000).toFixed(1)}M` : n >= 10_000 ? `${+(n / 1000).toFixed(1)}K` : n.toLocaleString("en-KE", { maximumFractionDigits: 0 });
const axisFmt = (ticks: number[]) => (n: number) => (ticks[ticks.length - 1] >= 10_000 ? compact(n) : n.toLocaleString("en-KE"));

function Tooltip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  const left = Math.min(Math.max(x + 12, 0), width - 170);
  return <div className="viz-tip" style={{ left, top: Math.max(y - 10, 0) }} role="status">{children}</div>;
}

/* ---------- Line + area (change over time), crosshair tooltip ---------- */
export function TrendChart({ data, format, height = 240, label }: {
  data: { x: string; label: string; value: number; sub?: string }[]; format: (n: number) => string; height?: number; label: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const pad = { l: 52, r: 18, t: 14, b: 28 };
  const iw = width - pad.l - pad.r, ih = height - pad.t - pad.b;
  const ticks = niceTicks(Math.max(...data.map((d) => d.value), 0));
  const top = ticks[ticks.length - 1] || 1;
  const fx = (i: number) => pad.l + (data.length < 2 ? iw / 2 : (i / (data.length - 1)) * iw);
  const fy = (v: number) => pad.t + ih - (v / top) * ih;
  const line = data.map((d, i) => `${i ? "L" : "M"}${fx(i).toFixed(1)},${fy(d.value).toFixed(1)}`).join("");
  const area = data.length ? `${line}L${fx(data.length - 1)},${fy(0)}L${fx(0)},${fy(0)}Z` : "";
  const every = Math.max(1, Math.ceil(data.length / Math.max(2, Math.floor(iw / 70))));
  const last = data.length - 1;
  const fmtAxis = axisFmt(ticks);
  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const bx = e.currentTarget.getBoundingClientRect();
    const rel = (e.clientX - bx.left) / bx.width;
    setHover(Math.round(rel * Math.max(data.length - 1, 0)));
  };
  const h = hover !== null ? data[hover] : null;
  return (
    <div ref={ref} className="viz" style={{ height }}>
      <svg width={width} height={height} role="img" aria-label={label}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={width - pad.r} y1={fy(t)} y2={fy(t)} className="viz-grid" />
            <text x={pad.l - 8} y={fy(t)} dy="0.32em" textAnchor="end" className="viz-axis">{fmtAxis(t)}</text>
          </g>
        ))}
        {data.map((d, i) => (i === last || (i % every === 0 && last - i >= every * 0.75)) && (
          <text key={d.x} x={fx(i)} y={height - 8} textAnchor={i === 0 ? "start" : i === last ? "end" : "middle"} className="viz-axis">{d.label}</text>
        ))}
        <path d={area} fill="var(--series-1)" opacity={0.1} />
        <path d={line} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        {last >= 0 && <circle cx={fx(last)} cy={fy(data[last].value)} r={4.5} fill="var(--series-1)" stroke="var(--panel)" strokeWidth={2} />}
        {h && hover !== null && (
          <g pointerEvents="none">
            <line x1={fx(hover)} x2={fx(hover)} y1={pad.t} y2={pad.t + ih} className="viz-cross" />
            <circle cx={fx(hover)} cy={fy(h.value)} r={5} fill="var(--series-1)" stroke="var(--panel)" strokeWidth={2} />
          </g>
        )}
        <rect x={pad.l} y={pad.t} width={Math.max(iw, 1)} height={ih} fill="transparent"
          onPointerMove={onMove} onPointerLeave={() => setHover(null)} onPointerDown={onMove} />
      </svg>
      {h && hover !== null && (
        <Tooltip x={fx(hover)} y={fy(h.value)} width={width}>
          <strong>{format(h.value)}</strong>
          <span>{h.label}{h.sub ? ` · ${h.sub}` : ""}</span>
        </Tooltip>
      )}
    </div>
  );
}

/* ---------- Columns (magnitude per bucket), per-bar tooltip ---------- */
export function ColumnChart({ data, format, height = 220, label, highlightMax = true }: {
  data: { x: string; label: string; value: number }[]; format: (n: number) => string; height?: number; label: string; highlightMax?: boolean;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const pad = { l: 52, r: 10, t: 22, b: 28 };
  const iw = width - pad.l - pad.r, ih = height - pad.t - pad.b;
  const ticks = niceTicks(Math.max(...data.map((d) => d.value), 0));
  const top = ticks[ticks.length - 1] || 1;
  const slot = iw / Math.max(data.length, 1);
  const bw = Math.min(24, Math.max(4, slot - 2));
  const fy = (v: number) => pad.t + ih - (v / top) * ih;
  const maxI = data.reduce((m, d, i) => (d.value > data[m].value ? i : m), 0);
  const every = Math.max(1, Math.ceil(data.length / Math.max(2, Math.floor(iw / 34))));
  const fmtAxis = axisFmt(ticks);
  const bar = (x: number, y: number, w: number, h: number) => {
    const r = Math.min(4, w / 2, h);
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  };
  return (
    <div ref={ref} className="viz" style={{ height }}>
      <svg width={width} height={height} role="img" aria-label={label}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={width - pad.r} y1={fy(t)} y2={fy(t)} className="viz-grid" />
            <text x={pad.l - 8} y={fy(t)} dy="0.32em" textAnchor="end" className="viz-axis">{fmtAxis(t)}</text>
          </g>
        ))}
        {data.map((d, i) => {
          const x = pad.l + i * slot + (slot - bw) / 2;
          const h = Math.max(0, fy(0) - fy(d.value));
          return (
            <g key={d.x} onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)} onPointerDown={() => setHover(i)}>
              <rect x={pad.l + i * slot} y={pad.t} width={slot} height={ih} fill="transparent" />
              {h > 0 && <path d={bar(x, fy(d.value), bw, h)} fill="var(--series-1)" opacity={hover === null || hover === i ? 1 : 0.45} />}
              {(i % every === 0) && <text x={x + bw / 2} y={height - 8} textAnchor="middle" className="viz-axis">{d.label}</text>}
              {highlightMax && i === maxI && d.value > 0 && hover === null && (
                <text x={x + bw / 2} y={fy(d.value) - 6} textAnchor="middle" className="viz-value">{format(d.value)}</text>
              )}
            </g>
          );
        })}
        <line x1={pad.l} x2={width - pad.r} y1={fy(0)} y2={fy(0)} className="viz-base" />
      </svg>
      {hover !== null && data[hover] && (
        <Tooltip x={pad.l + hover * slot + slot / 2} y={fy(data[hover].value)} width={width}>
          <strong>{format(data[hover].value)}</strong><span>{data[hover].label}</span>
        </Tooltip>
      )}
    </div>
  );
}

/* ---------- Segmented bar (one whole, split into parts) + legend with values ---------- */
export function SplitBar({ parts, format, label }: { parts: { key: string; label: string; value: number; slot: number; note?: string }[]; format: (n: number) => string; label: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  const [hover, setHover] = useState<string | null>(null);
  return (
    <div className="col" style={{ gap: 14 }}>
      <div className="viz-split" role="img" aria-label={label}>
        {total > 0 ? parts.filter((p) => p.value > 0).map((p) => (
          <div key={p.key} title={`${p.label}: ${format(p.value)}`} style={{ flexGrow: p.value, background: seriesColor(p.slot), opacity: hover && hover !== p.key ? 0.45 : 1 }}
            onPointerEnter={() => setHover(p.key)} onPointerLeave={() => setHover(null)} />
        )) : <div style={{ flexGrow: 1, background: "var(--line)" }} />}
      </div>
      <div className="viz-legend">
        {parts.map((p) => (
          <div key={p.key} className="viz-legend-row" onPointerEnter={() => setHover(p.key)} onPointerLeave={() => setHover(null)}>
            <span className="viz-key" style={{ background: seriesColor(p.slot) }} />
            <span className="grow">{p.label}{p.note && <span className="muted small"> · {p.note}</span>}</span>
            <span className="num" style={{ fontWeight: 600 }}>{format(p.value)}</span>
            <span className="num muted" style={{ width: 52 }}>{total ? `${Math.round((p.value / total) * 100)}%` : "—"}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ---------- Ranked horizontal bars (value at the tip) ---------- */
export function RankBars({ rows, format, empty = "No data" }: { rows: { key: string; label: string; sub?: string; value: number; extra?: ReactNode }[]; format: (n: number) => string; empty?: string }) {
  const max = Math.max(...rows.map((r) => r.value), 0);
  if (!rows.length) return <div className="muted small" style={{ padding: "8px 0" }}>{empty}</div>;
  return (
    <div className="viz-rank">
      {rows.map((r) => (
        <div key={r.key} className="viz-rank-row" title={`${r.label}: ${format(r.value)}`}>
          <div className="viz-rank-label"><div className="cell-main">{r.label}</div>{r.sub && <div className="cell-sub">{r.sub}</div>}</div>
          <div className="viz-rank-track">
            <div className="viz-rank-bar" style={{ width: `${max ? Math.max((r.value / max) * 100, 1.5) : 0}%` }} />
          </div>
          <div className="num viz-rank-val">{format(r.value)}{r.extra}</div>
        </div>
      ))}
    </div>
  );
}

/* ---------- Sparkline for stat tiles ---------- */
export function Sparkline({ values, width = 96, height = 30 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return null;
  const max = Math.max(...values, 1), min = Math.min(...values, 0);
  const fx = (i: number) => 2 + (i / (values.length - 1)) * (width - 6);
  const fy = (v: number) => 3 + (1 - (v - min) / (max - min || 1)) * (height - 6);
  const d = values.map((v, i) => `${i ? "L" : "M"}${fx(i).toFixed(1)},${fy(v).toFixed(1)}`).join("");
  const last = values.length - 1;
  return (
    <svg width={width} height={height} aria-hidden="true" className="viz-spark">
      <path d={d} fill="none" stroke="var(--faint)" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={fx(last)} cy={fy(values[last])} r={3} fill="var(--series-1)" stroke="var(--panel)" strokeWidth={1.5} />
    </svg>
  );
}
