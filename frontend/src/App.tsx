import "@fontsource-variable/outfit";
import { useLiveQuery } from "dexie-react-hooks";
import {
  BarChart3, Bell, ChevronDown, ChevronsLeft, ChevronsRight, ClipboardCheck, ClipboardList, Lock, Menu, Moon, PackageOpen,
  RefreshCw, ShoppingCart, Sun, Trash2, Truck, Wallet, WifiOff, Warehouse, type LucideIcon,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { initials } from "./components/layout";
import { ApprovalHost, Toasts } from "./components/ui";
import { logout } from "./lib/auth";
import { db, getMeta } from "./lib/db";
import { currentBusinessDay } from "./lib/orders";
import { can, session, syncState } from "./lib/store";
import { startSyncLoop, syncNow } from "./lib/sync";
import Count from "./screens/Count";
import Login from "./screens/Login";
import Orders from "./screens/Orders";
import POS from "./screens/POS";
import Receive from "./screens/Receive";
import Reports from "./screens/Reports";
import Setup from "./screens/Setup";
import Shift from "./screens/Shift";
import Stock from "./screens/Stock";
import SyncScreen from "./screens/SyncScreen";
import Wastage from "./screens/Wastage";

type Screen = "reports" | "pos" | "orders" | "shift" | "stock" | "receive" | "wastage" | "count" | "sync";
interface NavItem { id: Screen; label: string; title: string; icon: LucideIcon; perm?: string }
const SECTIONS: { title: string; items: NavItem[] }[] = [
  { title: "Overview", items: [{ id: "reports", label: "Dashboard", title: "Dashboard & reports", icon: BarChart3, perm: "reports.view" }] },
  { title: "Sell", items: [
    { id: "pos", label: "Point of sale", title: "Point of sale", icon: ShoppingCart, perm: "pos.access" },
    { id: "orders", label: "Open orders", title: "Open orders", icon: ClipboardList, perm: "pos.access" },
    { id: "shift", label: "My shift", title: "Cashier shift", icon: Wallet, perm: "cash.open_shift" },
  ] },
  { title: "Stock", items: [
    { id: "stock", label: "Stock levels", title: "Stock levels", icon: Warehouse, perm: "inventory.view" },
    { id: "receive", label: "Receive goods", title: "Receive goods", icon: Truck, perm: "inventory.receive" },
    { id: "wastage", label: "Wastage", title: "Wastage", icon: Trash2, perm: "inventory.wastage" },
    { id: "count", label: "Stock counts", title: "Stock counts", icon: ClipboardCheck, perm: "inventory.count" },
  ] },
  { title: "System", items: [{ id: "sync", label: "Sync & settings", title: "Sync & settings", icon: RefreshCw }] },
];
const ALL = SECTIONS.flatMap((s) => s.items);
const IDLE_LOCK_MS = 5 * 60 * 1000;

function lock() {
  logout();
  (window as unknown as { __taifaUpdate?: () => void }).__taifaUpdate?.();
}

export default function App() {
  const registered = useLiveQuery(() => getMeta<string>("deviceToken", ""), []);
  const user = session.use((s) => s.user);
  const theme = session.use((s) => s.theme);
  const [screen, setScreen] = useState<Screen>("pos");
  const [resumeOrderId, setResumeOrderId] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem("taifa-sidebar") === "1"; } catch { return false; } });
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("taifa-theme", theme); } catch { /* storage unavailable */ }
  }, [theme]);
  useEffect(() => { try { localStorage.setItem("taifa-sidebar", collapsed ? "1" : "0"); } catch { /* ignore */ } }, [collapsed]);
  useEffect(() => { if (registered) startSyncLoop(); }, [registered]);

  // Auto-lock after inactivity; the current order is kept.
  useEffect(() => {
    if (!user) return;
    const bump = () => session.set({ lastActivity: Date.now() });
    const events = ["pointerdown", "keydown"];
    events.forEach((e) => window.addEventListener(e, bump));
    const t = setInterval(() => Date.now() - session.get().lastActivity > IDLE_LOCK_MS && logout(), 15000);
    return () => { events.forEach((e) => window.removeEventListener(e, bump)); clearInterval(t); };
  }, [user]);

  useEffect(() => {
    if (!user) return;
    const allowed = ALL.filter((n) => !n.perm || can(n.perm, user));
    if (!allowed.some((n) => n.id === screen)) {
      const preferred = allowed.find((n) => n.id === "pos") ?? allowed[0];
      if (preferred) setScreen(preferred.id);
    }
  }, [user, screen]);

  if (registered === undefined) return null;
  if (!registered) return <><Setup /><Toasts /></>;
  if (!user) return <><Login /><Toasts /></>;

  const go = (s: Screen) => { setScreen(s); setMobileOpen(false); };
  const resume = (id: string) => { setResumeOrderId(id); go("pos"); };
  const current = ALL.find((n) => n.id === screen)!;
  return (
    <div className={`shell${collapsed ? " collapsed" : ""}${mobileOpen ? " mobile-open" : ""}`}>
      <Sidebar screen={screen} go={go} />
      {mobileOpen && <div className="scrim" onClick={() => setMobileOpen(false)} />}
      <div className="main">
        <TopBar title={current.title} collapsed={collapsed} onCollapse={() => setCollapsed(!collapsed)} onMenu={() => setMobileOpen(true)} go={go} />
        <OfflineNotice />
        <main className="content" style={screen === "pos" ? { overflow: "hidden" } : undefined}>
          {screen === "pos" && <POS resumeId={resumeOrderId} onResumed={() => setResumeOrderId(null)} />}
          {screen === "orders" && <Orders onResume={resume} />}
          {screen === "shift" && <Shift />}
          {screen === "stock" && <Stock />}
          {screen === "wastage" && <Wastage />}
          {screen === "receive" && <Receive />}
          {screen === "count" && <Count />}
          {screen === "reports" && <Reports />}
          {screen === "sync" && <SyncScreen />}
        </main>
      </div>
      <ApprovalHost />
      <Toasts />
    </div>
  );
}

function Sidebar({ screen, go }: { screen: Screen; go: (s: Screen) => void }) {
  const user = session.use((s) => s.user)!;
  const rejected = syncState.use((s) => s.rejected);
  const openOrders = useLiveQuery(() => db.orders.where("status").anyOf("open", "partially_paid", "awaiting_verification")
    .filter((o) => o.lines.some((l) => l.status === "active")).count(), []);
  const branch = useLiveQuery(() => getMeta<Record<string, string> | null>("branch", null), []);
  const counts: Partial<Record<Screen, number>> = { orders: openOrders || 0, sync: rejected };
  return (
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark">T</div><span className="brand-name">Taifa</span></div>
      <nav aria-label="Main">
        {SECTIONS.map((sec) => {
          const items = sec.items.filter((n) => !n.perm || can(n.perm, user));
          if (!items.length) return null;
          return (
            <div key={sec.title}>
              <div className="nav-section">{sec.title}</div>
              {items.map((n) => (
                <button key={n.id} className={`nav-item${screen === n.id ? " on" : ""}`} onClick={() => go(n.id)} title={n.label}
                  aria-current={screen === n.id ? "page" : undefined}>
                  <n.icon size={20} strokeWidth={2} />
                  <span className="nav-label">{n.label}</span>
                  {!!counts[n.id] && <span className="nav-count">{counts[n.id]}</span>}
                </button>
              ))}
            </div>
          );
        })}
      </nav>
      <div className="side-foot">
        <PackageOpen size={18} className="muted" />
        <span className="side-foot-text muted">{branch?.name ?? "Branch"} · {branch?.code}</span>
      </div>
    </aside>
  );
}

function TopBar({ title, collapsed, onCollapse, onMenu, go }: { title: string; collapsed: boolean; onCollapse: () => void; onMenu: () => void; go: (s: Screen) => void }) {
  const user = session.use((s) => s.user)!;
  const theme = session.use((s) => s.theme);
  const sync = syncState.use((s) => s);
  const day = useLiveQuery(() => currentBusinessDay(), []);
  const shift = useLiveQuery(() => db.shifts.where("cashier_id").equals(user.id).filter((s) => s.status === "open").first(), [user.id]);
  const [menu, setMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => { if (!menuRef.current?.contains(e.target as Node)) setMenu(false); };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [menu]);

  const state = sync.rejected
    ? { cls: "bad", text: `${sync.rejected} sync issue${sync.rejected > 1 ? "s" : ""}` }
    : !sync.hubReachable
      ? { cls: "warn", text: `Offline · ${sync.pending} pending` }
      : sync.pending
        ? { cls: "", text: `Syncing · ${sync.pending}` }
        : { cls: "ok", text: `Synced ${sync.lastSyncAt ? new Date(sync.lastSyncAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}` };
  const alerts = sync.openAlerts + sync.rejected;
  return (
    <header className="topbar">
      <button className="icon mobile-only" onClick={onMenu} aria-label="Open menu"><Menu size={20} /></button>
      <button className="icon desktop-only" onClick={onCollapse} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
        {collapsed ? <ChevronsRight size={20} /> : <ChevronsLeft size={20} />}
      </button>
      <h1>{title}</h1>
      <span className="grow" />
      <button className={`chip ${state.cls} hide-sm`} onClick={() => { void syncNow(); go("sync"); }} title="Sync status — click to sync now">
        {sync.hubReachable ? <RefreshCw size={16} className={sync.syncing ? "spin" : ""} /> : <WifiOff size={16} />}
        {state.text}
      </button>
      <span className="chip hide-sm" title="Business day">{day}</span>
      <button className="icon" onClick={() => session.set({ theme: theme === "dark" ? "light" : "dark" })} aria-label="Toggle theme">
        {theme === "dark" ? <Sun size={19} /> : <Moon size={19} />}
      </button>
      <button className="icon bell" onClick={() => go("sync")} aria-label={`${alerts} alerts`}>
        <Bell size={19} />{alerts > 0 && <span className="dot-count">{alerts > 99 ? "99+" : alerts}</span>}
      </button>
      <div ref={menuRef} style={{ position: "relative" }}>
        <button className="user-chip" onClick={() => setMenu(!menu)} aria-haspopup="menu" aria-expanded={menu}>
          <span className="avatar">{initials(user.name)}</span>
          <span className="hide-sm" style={{ fontWeight: 600 }}>{user.name.replace(/\s*\(.*\)/, "")}</span>
          <ChevronDown size={16} className="muted" />
        </button>
        {menu && (
          <div className="menu" role="menu">
            <div style={{ padding: "10px 12px" }}>
              <div style={{ fontWeight: 600 }}>{user.name}</div>
              <div className="muted small">{shift ? `Shift ${shift.number}` : "No open shift"}</div>
            </div>
            <button role="menuitem" onClick={() => { setMenu(false); void syncNow(); }}><RefreshCw size={17} /> Sync now</button>
            <button role="menuitem" onClick={() => { setMenu(false); lock(); }}><Lock size={17} /> Lock screen</button>
          </div>
        )}
      </div>
    </header>
  );
}

function OfflineNotice() {
  const reachable = syncState.use((s) => s.hubReachable);
  if (reachable) return null;
  return (
    <div className="notice warn" role="status">
      <WifiOff size={18} className="warn" />
      <span className="tag">Offline mode</span>
      <span>Hub unreachable — sales, receipts, stock and shifts are saved on this device and sync automatically. M-Pesa STK and shared tabs are paused.</span>
    </div>
  );
}
