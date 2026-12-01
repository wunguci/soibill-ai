// SoiBill logo: a receipt with a torn edge and a magnifying glass ("soi bill"), white on the accent colour.
// The same drawing is in public/logo-mark.svg (favicon) and docs/brand/. No pink or purple and no shape of any
// payment brand: the product uses simulated brands only.

export function LogoMark({ size = 36 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false" className="logo-mark">
      <rect width="32" height="32" rx="6" fill="#3346D3" />
      <path d="M8.5 5h11a1.5 1.5 0 0 1 1.5 1.5V23l-1.75 1.5L17.5 23l-1.75 1.5L14 23l-1.75 1.5L10.5 23l-1.75 1.5L7 23V6.5A1.5 1.5 0 0 1 8.5 5z" fill="#fff" />
      <rect x="9.5" y="8.5" width="9" height="1.6" rx=".8" fill="#3346D3" />
      <rect x="9.5" y="12" width="6.5" height="1.6" rx=".8" fill="#3346D3" opacity=".55" />
      <rect x="9.5" y="15.5" width="9" height="1.6" rx=".8" fill="#3346D3" />
      <circle cx="21.5" cy="20.5" r="7" fill="#3346D3" />
      <circle cx="21.5" cy="20.5" r="4.6" fill="#fff" fillOpacity=".14" stroke="#fff" strokeWidth="2" />
      <path d="M19.3 19.4a3 3 0 0 1 2.1-1.4" fill="none" stroke="#fff" strokeWidth="1.2" strokeLinecap="round" opacity=".85" />
      <path d="M25 24.1l3 3" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  );
}

/** Mark and word mark, with an optional second line (the store, or the role). */
export function Logo({ size = 36, sub }: { size?: number; sub?: string }) {
  return (
    <span className="logo-lock">
      <LogoMark size={size} />
      <span className="logo-text">
        <strong>SoiBill</strong>
        {sub ? <span>{sub}</span> : null}
      </span>
    </span>
  );
}
