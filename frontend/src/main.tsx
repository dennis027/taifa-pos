import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { registerSW } from "virtual:pwa-register";
import App from "./App";
import { session, toast } from "./lib/store";
import "./styles.css";

// Never reload mid-sale: tell the user an update is ready and apply it from the lock screen.
// With nobody signed in (setup or "Who's working?" screen) there is no sale to protect: update at once.
const updateSW = registerSW({
  onNeedRefresh() {
    if (!session.get().user) return void updateSW(true);
    (window as unknown as { __taifaUpdate?: () => void }).__taifaUpdate = () => void updateSW(true);
    toast("An update is ready — it will install next time you lock the screen", "info");
  },
  onOfflineReady() {
    toast("Ready to work offline", "ok");
  },
});

if (navigator.storage?.persist) void navigator.storage.persist();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
