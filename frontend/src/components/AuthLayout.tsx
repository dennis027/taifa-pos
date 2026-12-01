import { ShieldCheck, WifiOff, Zap } from "lucide-react";
import type { ReactNode } from "react";

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth">
      <aside className="auth-side">
        <div className="brand"><div className="brand-mark">T</div>Taifa</div>
        <div className="col" style={{ gap: 18 }}>
          <h2>Bar & restaurant management that keeps selling when the internet doesn't.</h2>
          <p>POS, stock, shifts and M-Pesa — every sale is saved on this device first and synced to the hub automatically.</p>
          <div className="col" style={{ gap: 12, marginTop: 12 }}>
            <div className="row"><WifiOff size={18} /> Works fully offline</div>
            <div className="row"><Zap size={18} /> Three taps to complete a sale</div>
            <div className="row"><ShieldCheck size={18} /> Every change audited</div>
          </div>
        </div>
        <div style={{ opacity: .7, fontSize: ".85em" }}>Taifa Bar & Restaurant</div>
      </aside>
      <main className="auth-main">{children}</main>
    </div>
  );
}
