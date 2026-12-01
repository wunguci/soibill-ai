import { useEffect, useState } from "react";
import { vi } from "./i18n/vi";
import { LogoIcon } from "./components/Icons";
import { SellerDashboard } from "./pages/SellerDashboard";
import { RiskOfficer } from "./pages/RiskOfficer";

const DEMO = String(import.meta.env.VITE_DEMO_MODE ?? "true").toLowerCase() === "true";
const OFFICER_HASH = "#/chuyen-vien";

function isOfficerHash(): boolean {
  return typeof window !== "undefined" && window.location.hash === OFFICER_HASH;
}

export function App() {
  const [officer, setOfficer] = useState<boolean>(isOfficerHash());
  useEffect(() => {
    const on = () => setOfficer(isOfficerHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const go = (to: "seller" | "officer") => {
    window.location.hash = to === "officer" ? OFFICER_HASH : "#/";
  };

  // The officer console is a full-width screen of its own, with its own side bar.
  if (officer) return <RiskOfficer onBack={() => go("seller")} />;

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
        <div className="topbar-right">
          {DEMO ? <span className="simulated">{vi.simulated}</span> : null}
          <button type="button" className="view-switch" onClick={() => go("officer")}>
            Bảng chuyên viên
          </button>
        </div>
      </header>
      <main>
        <SellerDashboard />
      </main>
    </div>
  );
}
