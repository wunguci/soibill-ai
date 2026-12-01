import type { ReactNode } from "react";
import { Logo } from "./Logo";

/** The header both pages share: logo and name on the left, page actions on the right. `wide` lets the content use
 * the full width (officer console); otherwise it lines up with the phone-width seller column. */
export function AppHeader({ sub, wide = false, children }: { sub?: string; wide?: boolean; children?: ReactNode }) {
  return (
    <header className={wide ? "hdr hdr-wide" : "hdr"}>
      <div className="hdr-in">
        <Logo sub={sub} />
        <div className="hdr-right">{children}</div>
      </div>
    </header>
  );
}
