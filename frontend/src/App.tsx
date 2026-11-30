import { vi } from "./i18n/vi";
import { SellerDashboard } from "./pages/SellerDashboard";

const DEMO = String(import.meta.env.VITE_DEMO_MODE ?? "true").toLowerCase() === "true";

export function App() {
  return (
    <div className="app">
      <header className="topbar">
        <p className="wordmark">
          <span>{vi.appName}</span>
        </p>
        {DEMO ? <span className="simulated">{vi.simulated}</span> : null}
      </header>
      <main>
        <SellerDashboard />
      </main>
    </div>
  );
}
