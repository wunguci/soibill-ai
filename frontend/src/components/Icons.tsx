// Small inline SVG icons (stroke style). All are decorative: callers put the meaning in text.
import type { ReactNode } from "react";

function Svg({ size = 20, color = "currentColor", width = 2, children }: { size?: number; color?: string; width?: number; children: ReactNode }) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth={width}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {children}
    </svg>
  );
}

type P = { size?: number; color?: string };

export const LogoIcon = (p: P) => (
  <Svg {...p}>
    <path d="M14 3H6v18h6" />
    <path d="M14 3l4 4v4" />
    <path d="M9 8h4" />
    <path d="M9 12h3" />
    <circle cx="17" cy="17" r="3" />
    <path d="M19.2 19.2L21.5 21.5" />
  </Svg>
);
export const UploadIcon = (p: P) => (
  <Svg {...p}>
    <path d="M12 16V4" />
    <path d="M7 9l5-5 5 5" />
    <path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
  </Svg>
);
export const CameraIcon = (p: P) => (
  <Svg {...p}>
    <path d="M4 8h3l2-3h6l2 3h3v11H4z" />
    <circle cx="12" cy="13" r="3.5" />
  </Svg>
);
export const ClipboardIcon = (p: P) => (
  <Svg {...p} width={1.8}>
    <rect x="8" y="3" width="8" height="4" rx="1" />
    <path d="M8 5H6a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-2" />
  </Svg>
);
export const LockIcon = (p: P) => (
  <Svg {...p}>
    <rect x="5" y="11" width="14" height="10" rx="2" />
    <path d="M8 11V8a4 4 0 0 1 8 0v3" />
  </Svg>
);
export const CheckIcon = (p: P) => (
  <Svg {...p} width={2.4}>
    <path d="M5 12.5l4.5 4.5L19 7.5" />
  </Svg>
);
export const WarnIcon = (p: P) => (
  <Svg {...p} width={2.2}>
    <path d="M12 8v5" />
    <path d="M12 16.5v.5" />
    <path d="M10.3 3.9L2.6 17.5A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
  </Svg>
);
export const ClockIcon = (p: P) => (
  <Svg {...p} width={2.2}>
    <circle cx="12" cy="12" r="8" />
    <path d="M12 8v4l3 2" />
  </Svg>
);
export const InfoIcon = (p: P) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 11v6" />
    <path d="M12 7.5v.5" />
  </Svg>
);
export const QuestionIcon = (p: P) => (
  <Svg {...p} width={2.2}>
    <circle cx="12" cy="12" r="9" />
    <path d="M9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.7.4-1.1.9-1.1 1.8" />
    <path d="M12 17v.5" />
  </Svg>
);
export const RetakeIcon = (p: P) => (
  <Svg {...p} width={2.2}>
    <path d="M4 12a8 8 0 0 1 13.7-5.7L20 8.5" />
    <path d="M20 4v4.5h-4.5" />
    <path d="M20 12a8 8 0 0 1-13.7 5.7L4 15.5" />
    <path d="M4 20v-4.5h4.5" />
  </Svg>
);
export const StopIcon = (p: P) => (
  <Svg {...p}>
    <path d="M8 3h8l5 5v8l-5 5H8l-5-5V8z" />
    <path d="M9 12h6" />
  </Svg>
);
export const LedgerIcon = (p: P) => (
  <Svg {...p}>
    <path d="M5 4h11l3 3v13H5z" />
    <path d="M9 10h6" />
    <path d="M9 14h4" />
  </Svg>
);
export const SearchIcon = (p: P) => (
  <Svg {...p}>
    <circle cx="11" cy="11" r="6" />
    <path d="M20 20l-4.2-4.2" />
    <path d="M9 11h4" />
  </Svg>
);
