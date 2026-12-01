// Icons of both pages: the Lucide set from react-icons, wrapped so every call site keeps `size` and `color`.
// All are decorative (aria-hidden): the meaning is always in the text next to them.
import type { IconType } from "react-icons";
import {
  LuArrowLeft, LuBadgeCheck, LuCamera, LuChartColumn, LuCheck, LuCircleHelp, LuClipboardPaste, LuClock, LuDownload,
  LuExternalLink, LuEye, LuEyeOff, LuFileText, LuFlaskConical, LuGavel, LuHistory, LuInbox, LuInfo, LuLayers,
  LuLayoutTemplate, LuListChecks, LuLock, LuLogIn, LuLogOut, LuNotebookText, LuOctagonX, LuPlay, LuReceiptText,
  LuRefreshCw, LuRotateCcw, LuScale, LuScanSearch, LuSearch, LuSettings2, LuShieldCheck, LuTrash2, LuTriangleAlert,
  LuUpload, LuUser, LuX, LuZoomIn, LuChevronLeft, LuChevronRight, LuPencil,
} from "react-icons/lu";

type P = { size?: number; color?: string };

const wrap = (Icon: IconType) =>
  function Wrapped({ size = 20, color }: P) {
    return <Icon aria-hidden="true" focusable="false" size={size} color={color} />;
  };

// Result screen and evidence rows
export const UploadIcon = wrap(LuUpload);
export const CameraIcon = wrap(LuCamera);
export const ClipboardIcon = wrap(LuClipboardPaste);
export const LockIcon = wrap(LuLock);
export const CheckIcon = wrap(LuCheck);
export const WarnIcon = wrap(LuTriangleAlert);
export const ClockIcon = wrap(LuClock);
export const InfoIcon = wrap(LuInfo);
export const QuestionIcon = wrap(LuCircleHelp);
export const RetakeIcon = wrap(LuRotateCcw);
export const StopIcon = wrap(LuOctagonX);
export const LedgerIcon = wrap(LuNotebookText);
export const SearchIcon = wrap(LuScanSearch);

// Seller page
export const ScanIcon = wrap(LuScanSearch);
export const TrashIcon = wrap(LuTrash2);
export const ZoomIcon = wrap(LuZoomIn);
export const HistoryIcon = wrap(LuHistory);
export const SettingsIcon = wrap(LuSettings2);
export const BadgeIcon = wrap(LuBadgeCheck);
export const ShieldIcon = wrap(LuShieldCheck);
export const PlayIcon = wrap(LuPlay);
export const FlaskIcon = wrap(LuFlaskConical);
export const ReceiptIcon = wrap(LuReceiptText);
export const LayersIcon = wrap(LuLayers);
export const ListChecksIcon = wrap(LuListChecks);
export const RefreshIcon = wrap(LuRefreshCw);

// Officer page
export const InboxIcon = wrap(LuInbox);
export const ChartIcon = wrap(LuChartColumn);
export const DownloadIcon = wrap(LuDownload);
export const UserIcon = wrap(LuUser);
export const EyeIcon = wrap(LuEye);
export const EyeOffIcon = wrap(LuEyeOff);
export const LoginIcon = wrap(LuLogIn);
export const LogoutIcon = wrap(LuLogOut);
export const BackIcon = wrap(LuArrowLeft);
export const ExternalIcon = wrap(LuExternalLink);
export const GavelIcon = wrap(LuGavel);
export const FileTextIcon = wrap(LuFileText);
export const TemplateIcon = wrap(LuLayoutTemplate);
export const ScaleIcon = wrap(LuScale);
export const CloseIcon = wrap(LuX);
export const FindIcon = wrap(LuSearch);
export const PrevIcon = wrap(LuChevronLeft);
export const NextIcon = wrap(LuChevronRight);
export const EditIcon = wrap(LuPencil);
