import type { ReactNode } from "react";

/** Bar fixed at the bottom of the screen: one primary action and at most one secondary. */
export function ActionBar({ children }: { children: ReactNode }) {
  return (
    <div className="actionbar" role="region" aria-label="Thao tác">
      <div className="inner">{children}</div>
    </div>
  );
}
