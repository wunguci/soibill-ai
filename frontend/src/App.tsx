import { useEffect, useState } from "react";
import { vi } from "./i18n/vi";
import { AppHeader } from "./components/AppHeader";
import { ShieldIcon } from "./components/Icons";
import { TITLE_OFFICER, TITLE_SELLER } from "./lib/brand";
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
  useEffect(() => {
    document.title = officer ? TITLE_OFFICER : TITLE_SELLER;
  }, [officer]);

  const go = (to: "seller" | "officer") => {
    window.location.hash = to === "officer" ? OFFICER_HASH : "#/";
  };

  // The officer console is a full-width screen of its own, with its own header and side bar.
  if (officer) return <RiskOfficer onBack={() => go("seller")} />;

  return (
    <>
      <AppHeader sub={DEMO ? vi.store.demoName : vi.tagline}>
        {DEMO ? <span className="hdr-tag">{vi.simulated}</span> : null}
        <button type="button" className="hdr-btn" onClick={() => go("officer")}>
          <ShieldIcon size={16} />
          Bảng chuyên viên
        </button>
      </AppHeader>
      <div className="app">
        <main>
          <SellerDashboard />
        </main>
      </div>
    </>
  );
}
