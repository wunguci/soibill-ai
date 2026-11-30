import { vi } from "./i18n/vi";
import { LogoIcon } from "./components/Icons";
import { SellerDashboard } from "./pages/SellerDashboard";

const DEMO = String(import.meta.env.VITE_DEMO_MODE ?? "true").toLowerCase() === "true";

export function App() {
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden="true">
            <LogoIcon size={22} color="#fff" />
          </span>
          <div className="brand-text">
            <p className="wordmark">{vi.appName}</p>
            {DEMO ? <span className="store">{vi.store.demoName}</span> : null}
          </div>
        </div>
        {DEMO ? <span className="simulated">{vi.simulated}</span> : null}
      </header>
      <main>
        <SellerDashboard />
      </main>
    </div>
  );
}
