import "@fontsource-variable/outfit";
import { useLiveQuery } from "dexie-react-hooks";
import {
  BarChart3, Bell, ChevronDown, ChevronsLeft, ChevronsRight, ClipboardCheck, ClipboardList, Lock, Menu, Moon, PackageOpen,
  RefreshCw, Settings, ShoppingCart, Sun, Users, Trash2, Truck, Wallet, WifiOff, Warehouse, type LucideIcon,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { initials } from "./components/layout";
import { ApprovalHost, Toasts } from "./components/ui";
import { logout } from "./lib/auth";
import { db, getMeta } from "./lib/db";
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
import Staff from "./screens/Staff";
import Stock from "./screens/Stock";
import SyncScreen from "./screens/SyncScreen";
import Wastage from "./screens/Wastage";

type Screen = "staff" | "reports" | "pos" | "orders" | "shift" | "stock" | "receive" | "wastage" | "count" | "sync";
interface NavItem { id: Screen; label: string; title: string; icon: LucideIcon; perm?: string }
const SECTIONS: { title: string; items: NavItem[] }[] = [
  { title: "Sell", items: [
    { id: "pos", label: "Sell", title: "Sell", icon: ShoppingCart, perm: "pos.access" },
    { id: "orders", label: "Open bills", title: "Open bills", icon: ClipboardList, perm: "pos.access" },
    { id: "shift", label: "My cash", title: "My cash", icon: Wallet, perm: "cash.open_shift" },
  ] },
  { title: "Stock", items: [
    { id: "stock", label: "Stock", title: "Stock", icon: Warehouse, perm: "inventory.view" },
    { id: "receive", label: "New delivery", title: "New delivery", icon: Truck, perm: "inventory.receive" },
    { id: "wastage", label: "Spoilt & broken", title: "Spoilt & broken", icon: Trash2, perm: "inventory.wastage" },
    { id: "count", label: "Stock take", title: "Stock take", icon: ClipboardCheck, perm: "inventory.count" },
  ] },
  { title: "Manage", items: [
    { id: "reports", label: "Reports", title: "Reports", icon: BarChart3, perm: "reports.view" },
    { id: "staff", label: "Staff", title: "Staff", icon: Users, perm: "admin.users" },
    { id: "sync", label: "Settings", title: "Settings", icon: Settings },
  ] },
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
          {screen === "staff" && <Staff />}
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
    ? { cls: "bad", text: "Needs attention" }
    : !sync.hubReachable
      ? { cls: "warn", text: "Offline" }
      : sync.pending
        ? { cls: "", text: "Saving…" }
        : { cls: "ok", text: "Online" };
  const isAdmin = can("reports.view", user);
  const alerts = sync.openAlerts + sync.rejected;
  return (
    <header className="topbar">
      <button className="icon mobile-only" onClick={onMenu} aria-label="Open menu"><Menu size={20} /></button>
      <button className="icon desktop-only" onClick={onCollapse} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
        {collapsed ? <ChevronsRight size={20} /> : <ChevronsLeft size={20} />}
      </button>
      <h1>{title}</h1>
      <span className="grow" />
      <button className={`chip ${state.cls} hide-sm`} onClick={() => { void syncNow(); go("sync"); }} title={sync.pending ? `${sync.pending} change(s) waiting to be sent` : "Everything is saved"}>
        {sync.hubReachable ? <RefreshCw size={16} className={sync.syncing ? "spin" : ""} /> : <WifiOff size={16} />}
        {state.text}
      </button>
      <button className="icon" onClick={() => session.set({ theme: theme === "dark" ? "light" : "dark" })}
        aria-label={theme === "dark" ? "Light mode" : "Dark mode"} title={theme === "dark" ? "Light mode" : "Dark mode"}>
        {theme === "dark" ? <Sun size={19} /> : <Moon size={19} />}
      </button>
      {isAdmin && <button className="icon bell" onClick={() => go("sync")} aria-label={`${alerts} alerts`}>
        <Bell size={19} />{alerts > 0 && <span className="dot-count">{alerts > 99 ? "99+" : alerts}</span>}
      </button>}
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
              <div className="muted small">{shift ? "Cash drawer open" : "Cash drawer not open"}</div>
            </div>
            <button role="menuitem" onClick={() => session.set({ theme: theme === "dark" ? "light" : "dark" })}>
              {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />} {theme === "dark" ? "Light mode" : "Dark mode"}
            </button>
            <button role="menuitem" onClick={() => { setMenu(false); lock(); }}><Lock size={17} /> Log out</button>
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
      <span className="tag">Offline</span>
      <span>Keep working — everything is saved on this device and sent automatically when the connection is back.</span>
    </div>
  );
}
