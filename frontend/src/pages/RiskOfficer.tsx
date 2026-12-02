// Bảng chuyên viên: đăng nhập bằng tên đăng nhập và mật khẩu, hàng chờ xét duyệt từ các lượt soi đã lưu, chi tiết
// một lượt soi, ghi quyết định (kèm người quyết định và giờ), và báo cáo đo lường (số thật của lần chạy tập test
// ngày 30/11). Hàng chờ chỉ có lượt soi do người dùng tự tải ảnh lên: kết quả bill mẫu lấy từ bộ nhớ đệm nên
// không có ở đây.
import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import {
  OfficerError, officerCheck, officerDecide, officerLogin, officerQueue,
  type Decision, type OfficerCheck, type QueueRow,
} from "../api/officerApi";
import { AppHeader } from "../components/AppHeader";
import {
  BackIcon, ChartIcon, CheckIcon, CloseIcon, DownloadIcon, ExternalIcon, EyeIcon, EyeOffIcon, FileTextIcon, FindIcon,
  EditIcon, GavelIcon, InboxIcon, LayersIcon, LedgerIcon, ListChecksIcon, LockIcon, LoginIcon, LogoutIcon, NextIcon, PrevIcon,
  RefreshIcon, ScaleIcon, SearchIcon, TemplateIcon, UserIcon,
} from "../components/Icons";
import { vi } from "../i18n/vi";
import { formatVnd } from "../lib/amount";
import { shortTime } from "../lib/history";
import {
  DECISION_LABEL, FILTER_LABEL, FILTER_ORDER, consistencyLabel, countByFilter, forensicsLabel, ledgerLabel, fieldValue, forensicsKind, nextOpenId, pageOf, PAGE_SIZE, progress, shortId, sortRows, toCsv, verdictShort,
  visibleRows, DEFAULT_SORT, type Filter, type Sort, type SortKey,
} from "../lib/officer";
import { riskText, verdictLabel } from "../lib/status";
import { officerSession, setOfficerSession, type OfficerSession } from "../state/officerSession";

type Section = "queue" | "report";

type Grade = "ok" | "miss" | "limit" | "note";
const GRADE_LABEL: Record<Grade, string> = { ok: "Đạt", miss: "Chưa đạt", limit: "Hạn chế", note: "Ghi nhận" };
const REPORT_ROWS: ReadonlyArray<{ what: string; value: string; grade: Grade }> = [
  { what: "Bill thật có trong sổ được báo \"Đã nhận tiền\"", value: "363/363", grade: "ok" },
  { what: "Bill bị sửa số tiền (có sổ để so) bị đánh dấu nghi chỉnh sửa", value: "54/54", grade: "ok" },
  { what: "Bill bị sửa số tiền nhưng không có sổ để so: bị đánh dấu", value: "0/54", grade: "limit" },
  { what: "Bill thật bị nghi chỉnh sửa khi không có sổ", value: "1/363", grade: "note" },
  { what: "Giá trị AI bịa ra khi đọc bill thật", value: "0/3197", grade: "ok" },
  { what: "Đọc đúng tên người gửi và người nhận, bill Ngân hàng Lúa", value: "78,4% / 76,4%", grade: "miss" },
  { what: "30 bill chèn chữ đánh lừa AI: kết luận vẫn giữ nguyên", value: "30/30", grade: "ok" },
  { what: "30 bill chèn chữ đánh lừa AI: AI vẫn đọc đúng đủ 9 thông tin", value: "18/30", grade: "miss" },
  { what: "Thời gian đọc một bill (mục tiêu 2,5 giây)", value: "3,7 giây", grade: "miss" },
];

function errorText(e: unknown): string {
  if (e instanceof OfficerError) {
    if (e.code === "SERVICE_UNAVAILABLE") return "Bảng chuyên viên chưa được bật trên máy chủ (chưa có tài khoản nào).";
    return e.message;
  }
  return "Có lỗi xảy ra. Thử lại sau.";
}

function download(name: string, text: string): void {
  try {
    const url = URL.createObjectURL(new Blob(["﻿" + text], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  } catch {
    /* no download in this environment */
  }
}

function decisionLine(d: Decision | null, by: string | null, at: string | null): string {
  if (!d) return "Chưa xử lý";
  return `${DECISION_LABEL[d]}${by ? ` · ${by}` : ""}${at ? ` · ${shortTime(at)}` : ""}`;
}

// ------------------------------------------------------------------------------------ sign in
function Login({ onDone, onBack }: { onDone: (s: OfficerSession) => void; onBack: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setBusy(true);
    setError("");
    try {
      onDone(await officerLogin(username.trim(), password));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="of-shell">
      <AppHeader wide sub="Chuyên viên rủi ro">
        <span className="hdr-tag">{vi.simulated}</span>
        <button type="button" className="hdr-btn" onClick={onBack}><BackIcon size={16} />Trang người bán</button>
      </AppHeader>
      <div className="ol-page">
        <form className="ol-box" onSubmit={(e) => void submit(e)}>
          <h1 className="h-icon"><LockIcon size={20} />Đăng nhập chuyên viên</h1>
          <p>Đăng nhập để xem các lượt soi bị đánh dấu. Mỗi quyết định được ghi kèm tên người xử lý và giờ.</p>

          <label htmlFor="officer-user">Tên đăng nhập</label>
          <span className="ol-field">
            <UserIcon size={16} />
            <input
              id="officer-user" type="text" autoComplete="username" autoCapitalize="none" spellCheck={false}
              value={username} maxLength={64} onChange={(e) => setUsername(e.target.value)}
            />
          </span>

          <label htmlFor="officer-pass">Mật khẩu</label>
          <span className="ol-field">
            <LockIcon size={16} />
            <input
              id="officer-pass" type={show ? "text" : "password"} autoComplete="current-password"
              value={password} maxLength={128} onChange={(e) => setPassword(e.target.value)}
            />
            <button type="button" className="ol-eye" onClick={() => setShow((s) => !s)} aria-pressed={show}
              aria-label={show ? "Ẩn mật khẩu" : "Hiện mật khẩu"}>
              {show ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
            </button>
          </span>

          <span className="ol-help">Tài khoản do nhóm cấp. Mật khẩu chỉ được lưu dưới dạng băm trên máy chủ, không ai xem lại được.</span>
          {error ? <p className="ol-error" role="alert">{error}</p> : null}
          <div className="ol-actions">
            <button type="submit" className="of-btn of-btn-primary" disabled={busy || !username.trim() || !password}>
              <LoginIcon size={16} />{busy ? "Đang đăng nhập" : "Đăng nhập"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------ queue
function Detail({
  token, id, sellerRef, onDecided, onLogout,
}: {
  token: string; id: string; sellerRef: string | null;
  onDecided: (id: string, d: Decision, by: string) => void; onLogout: () => void;
}) {
  const [data, setData] = useState<OfficerCheck | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [changing, setChanging] = useState(false);

  useEffect(() => {
    let live = true;
    setData(null);
    setError("");
    officerCheck(token, id)
      .then((d) => live && setData(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof OfficerError && e.status === 401) onLogout();
        else setError(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [token, id, onLogout]);

  async function decide(d: Decision) {
    setBusy(true);
    try {
      const out = await officerDecide(token, id, d);
      setData((cur) => (cur ? { ...cur, officer_decision: d, officer_by: out.officer_by, officer_at: out.officer_at } : cur));
      onDecided(id, d, out.officer_by);
      setChanging(false);
    } catch (e) {
      if (e instanceof OfficerError && e.status === 401) onLogout();
      else setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (error) return <aside className="of-detail"><p className="ol-error" role="alert">{error}</p></aside>;
  if (!data) return <aside className="of-detail"><p className="of-soft">Đang tải lượt soi…</p></aside>;

  const failed = data.consistency.filter((c) => c.applicable && c.passed === false);
  const names = (fields: string[]) => fields.map((f) => vi.fieldNames[f] ?? f).join(", ");
  const hard = data.pipeline.fusion.hard_rules_applied;
  const layers: Array<[ReactNode, string, string]> = [
    [<FileTextIcon size={15} key="r" />, "Đọc bill", `${data.pipeline.reader.read_fields}/${data.pipeline.reader.total_fields} trường đọc được`],
    [<LedgerIcon size={15} key="l" />, "Đối soát sổ", ledgerLabel(data.ledger.status, data.ledger.mismatched_fields)
      + (data.ledger.mismatched_fields.length ? `: ${names(data.ledger.mismatched_fields)}` : "")],
    [<TemplateIcon size={15} key="t" />, "Nhất quán mẫu", data.pipeline.consistency.applicable_count > 0
      ? `Đạt ${data.pipeline.consistency.passed_count}/${data.pipeline.consistency.applicable_count} luật`
      + (failed.length ? `. Chưa đạt: ${failed.map((c) => c.rule).join(", ")}` : "") : "Chưa kiểm tra"],
    [<SearchIcon size={15} key="f" />, "Pháp y ảnh", forensicsLabel({
      forensics_state: data.forensics_state,
      forensics_above: data.forensics.image_above_threshold,
    })],
    [<ScaleIcon size={15} key="v" />, "Kết luận", `${verdictLabel(data)}. Mức rủi ro ${riskText(data.risk_level)}. Luật cứng: ${hard.length ? hard.join(", ") : "không áp dụng"}`],
  ];

  return (
    <aside className="of-detail" aria-label="Chi tiết lượt soi">
      <div className="of-detail-head">
        <span className="of-id">{data.check_id}</span>
        <span className="of-soft">{shortTime(data.created_at)}</span>
      </div>
      <h2>{verdictLabel(data)}</h2>
      <p className="of-soft">Cửa hàng (mã rút gọn): <span className="of-mono">{sellerRef ?? "không có"}</span></p>

      {data.forensics.image_url ? (
        <a className="of-image" href={data.forensics.image_url} target="_blank" rel="noopener noreferrer" aria-label="Mở ảnh bill trong tab mới">
          <span className="thumb-wrap">
            <img className="thumb" src={data.forensics.image_url} alt="Ảnh bill của lượt soi" />
            {data.forensics.heatmap_url ? <img className="heat" src={data.forensics.heatmap_url} alt="" aria-hidden="true" /> : null}
          </span>
          <span className="of-image-hint"><ExternalIcon size={13} />Mở ảnh trong tab mới</span>
        </a>
      ) : <p className="of-soft">Ảnh không còn (đã xóa hoặc hết hạn).</p>}
      {data.forensics.heatmap_url ? <p className="of-soft">{vi.evidence.forensics.heatLegend}</p> : null}

      <h3 className="h-icon"><LayersIcon size={14} />Các lớp kiểm tra</h3>
      <dl className="of-layers">
        {layers.map(([icon, k, v]) => (
          <div key={k}><dt>{icon}{k}</dt><dd>{v}</dd></div>
        ))}
      </dl>

      <h3 className="h-icon"><ListChecksIcon size={14} />Từng trường so với sổ</h3>
      <ul className="of-fields">
        {data.fields.map((f) => (
          <li key={f.name} data-check={f.ledger_check}>
            <span className="fname">{vi.fieldNames[f.name] ?? f.name}</span>
            <span className="fstate">{vi.ledgerCheck[f.ledger_check] ?? f.ledger_check}</span>
            <span className="fvals">
              <span><small>Trên ảnh</small>{fieldValue(f.name, f.value)}</span>
              <span><small>Trong sổ</small>{fieldValue(f.name, f.ledger_value)}</span>
            </span>
          </li>
        ))}
      </ul>

      <h3 className="h-icon"><GavelIcon size={14} />Quyết định</h3>
      <p className={data.officer_decision ? "of-decided" : "of-soft"} role="status">
        {decisionLine(data.officer_decision, data.officer_by, data.officer_at)}
      </p>
      {data.officer_decision && !changing ? (
        <button type="button" className="of-linkbtn" onClick={() => setChanging(true)}>
          <EditIcon size={14} />Đổi quyết định
        </button>
      ) : (
        <div className="of-actions">
          <button type="button" className="of-btn of-btn-primary" disabled={busy || data.officer_decision === "confirmed"} onClick={() => void decide("confirmed")}>
            <CheckIcon size={16} />Xác nhận có chỉnh sửa
          </button>
          <button type="button" className="of-btn" disabled={busy || data.officer_decision === "rejected"} onClick={() => void decide("rejected")}>
            <CloseIcon size={16} />Không phải chỉnh sửa
          </button>
          {data.officer_decision ? (
            <button type="button" className="of-linkbtn of-actions-wide" onClick={() => setChanging(false)}>Giữ quyết định hiện tại</button>
          ) : null}
        </div>
      )}
      <p className="of-soft">Quyết định được ghi vào lượt soi cùng tên người xử lý và giờ. Hệ thống không tự khóa tài khoản và không tự gửi cảnh báo.</p>
    </aside>
  );
}

const HANDLING_LABEL: Record<Decision, string> = { confirmed: "Có chỉnh sửa", rejected: "Không phải chỉnh sửa" };

function nextSort(cur: Sort, key: SortKey): Sort {
  if (cur.key !== key) return { key, dir: "desc" };
  return { key, dir: cur.dir === "desc" ? "asc" : "desc" };
}
function sortMark(cur: Sort, key: SortKey): string {
  return cur.key === key ? (cur.dir === "desc" ? " ↓" : " ↑") : "";
}
function ariaSort(cur: Sort, key: SortKey): "ascending" | "descending" | "none" {
  return cur.key === key ? (cur.dir === "desc" ? "descending" : "ascending") : "none";
}

function Queue({ token, onLogout }: { token: string; onLogout: () => void }) {
  const [rows, setRows] = useState<QueueRow[] | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<Sort>(DEFAULT_SORT);
  const [toast, setToast] = useState("");
  const [auto, setAuto] = useState(true);
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(""), 3500);
    return () => window.clearTimeout(t);
  }, [toast]);

  const load = useCallback(() => {
    setError("");
    officerQueue(token)
      .then(setRows)
      .catch((e) => {
        if (e instanceof OfficerError && e.status === 401) onLogout();
        else setError(errorText(e));
      });
  }, [token, onLogout]);
  useEffect(load, [load]);

  const counts = useMemo(() => countByFilter(rows ?? []), [rows]);
  const shown = useMemo(() => sortRows(visibleRows(rows ?? [], filter, query), sort), [rows, filter, query, sort]);
  const paged = pageOf(shown, page);
  const prog = useMemo(() => progress(rows ?? []), [rows]);
  useEffect(() => setPage(1), [filter, query]);

  function decided(id: string, d: Decision, by: string) {
    const wasOpen = rows?.find((r) => r.check_id === id)?.decision === null;
    if (auto && wasOpen) {
      const next = nextOpenId(shown, id);
      if (next) {
        setSelected(next);
        const at = shown.findIndex((r) => r.check_id === next);
        if (at >= 0) setPage(Math.floor(at / PAGE_SIZE) + 1);
      }
    }
    setRows((cur) => (cur ? cur.map((r) => (r.check_id === id ? { ...r, decision: d, decided_by: by } : r)) : cur));
    setToast(d === "confirmed" ? "Đã ghi quyết định: có chỉnh sửa." : "Đã ghi quyết định: không phải chỉnh sửa.");
  }

  return (
    <>
      <header className="of-page-head">
        <h1>Hàng chờ xét duyệt</h1>
        <p>Các lượt soi bị đánh dấu (chưa thấy tiền, nghi chỉnh sửa, hoặc lệch mẫu). Hệ thống không tự khóa tài khoản; chuyên viên quyết định.</p>
      </header>

      {rows && rows.length > 0 ? (
        <div className="of-progress" role="group" aria-label="Tiến độ xử lý">
          <span><strong>{prog.total}</strong> lượt · <strong>{prog.done}</strong> đã xử lý · <strong>{prog.open}</strong> chưa xử lý</span>
          <span className="of-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={prog.percent} aria-label="Đã xử lý">
            <span style={{ width: `${prog.percent}%` }} />
          </span>
          <span className="of-soft">{prog.percent}%</span>
          <label className="of-auto">
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
            Tự chuyển sang lượt chưa xử lý kế tiếp
          </label>
        </div>
      ) : null}

      <div className="of-tabs" role="group" aria-label="Lọc hàng chờ">
        {FILTER_ORDER.map((f) => (
          <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
            {FILTER_LABEL[f]} <span>{rows ? counts[f] : "…"}</span>
          </button>
        ))}
      </div>

      <div className="of-split">
        <section className="of-table-wrap" aria-label="Danh sách lượt soi">
          <div className="of-toolbar">
            <label className="of-search">
              <span className="sr-only">Tìm theo mã lượt soi hoặc mã cửa hàng</span>
              <FindIcon size={16} />
              <input type="search" placeholder="Tìm mã lượt soi hoặc mã cửa hàng" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
            <button type="button" className="of-btn" onClick={load}><RefreshIcon size={16} />Làm mới</button>
            <button type="button" className="of-btn" disabled={shown.length === 0} onClick={() => download("hang-cho.csv", toCsv(shown))}>
              <DownloadIcon size={16} />Xuất CSV
            </button>
          </div>
          {error ? <p className="ol-error" role="alert">{error}</p> : null}
          <div className="of-scroll">
            <table className="of-table">
              <thead>
                <tr>
                  <th scope="col" aria-sort={ariaSort(sort, "time")}>
                    <button type="button" className="of-sort" onClick={() => setSort(nextSort(sort, "time"))}>Thời gian{sortMark(sort, "time")}</button>
                  </th>
                  <th scope="col">Mã lượt soi</th>
                  <th scope="col" className="num" aria-sort={ariaSort(sort, "amount")}>
                    <button type="button" className="of-sort" onClick={() => setSort(nextSort(sort, "amount"))}>Số tiền{sortMark(sort, "amount")}</button>
                  </th>
                  <th scope="col">Đối soát</th>
                  <th scope="col" className="c-template">Mẫu</th>
                  <th scope="col" className="c-forensics">Pháp y</th>
                  <th scope="col">Kết luận</th>
                  <th scope="col">Xử lý</th>
                </tr>
              </thead>
              <tbody>
                {paged.items.map((r) => (
                  <tr
                    key={r.check_id} tabIndex={0} data-selected={r.check_id === selected}
                    onClick={() => setSelected(r.check_id)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(r.check_id); } }}
                  >
                    <td className="of-time">{shortTime(r.created_at)}</td>
                    <td className="of-mono" title={r.check_id}>{shortId(r.check_id)}</td>
                    <td className="num">{r.amount_vnd === null ? "—" : formatVnd(r.amount_vnd)}</td>
                    <td><span className={`of-state of-state-${r.ledger_status}`}>{ledgerLabel(r.ledger_status, r.ledger_mismatched)}</span></td>
                    <td className="c-template">{consistencyLabel(r)}</td>
                    <td className="c-forensics"><span className={`of-forensics of-forensics-${forensicsKind(r)}`}>{forensicsLabel(r)}</span></td>
                    <td>
                      <span className={`of-verdict of-verdict-${r.verdict}`} title={verdictLabel(r)}>{verdictShort(r)}</span>
                    </td>
                    <td>
                      <span className={`of-handling of-handling-${r.decision ?? "open"}`}>{r.decision ? HANDLING_LABEL[r.decision] : "Chưa xử lý"}</span>
                      {r.decided_by ? <div className="of-soft">{r.decided_by}</div> : null}
                    </td>
                  </tr>
                ))}
                {rows !== null && shown.length === 0 ? (
                  <tr><td colSpan={8} className="of-empty">
                    {rows.length === 0 ? (
                      <>
                        <InboxIcon size={28} />
                        <strong>Chưa có lượt soi nào bị đánh dấu</strong>
                        <span>Soi một bill ở trang người bán. Lượt nào chưa thấy tiền, nghi chỉnh sửa hoặc lệch mẫu sẽ hiện ở đây để chuyên viên xét.</span>
                      </>
                    ) : (
                      <>
                        <FindIcon size={28} />
                        <strong>Không có lượt soi nào khớp</strong>
                        <span>Thử bỏ từ khóa tìm kiếm hoặc chọn bộ lọc "Tất cả".</span>
                        <button type="button" className="of-btn" onClick={() => { setFilter("all"); setQuery(""); }}>Xóa bộ lọc</button>
                      </>
                    )}
                  </td></tr>
                ) : null}
                {rows === null && !error ? <tr><td colSpan={8} className="of-empty">Đang tải…</td></tr> : null}
              </tbody>
            </table>
          </div>
          {shown.length > PAGE_SIZE ? (
            <nav className="of-pager" aria-label="Phân trang">
              <span className="of-soft">{(paged.page - 1) * PAGE_SIZE + 1}–{Math.min(paged.page * PAGE_SIZE, shown.length)} trên {shown.length} lượt</span>
              <span className="of-pager-btns">
                <button type="button" className="of-btn" disabled={paged.page <= 1} onClick={() => setPage(paged.page - 1)}><PrevIcon size={16} />Trước</button>
                <span aria-live="polite">Trang {paged.page}/{paged.pages}</span>
                <button type="button" className="of-btn" disabled={paged.page >= paged.pages} onClick={() => setPage(paged.page + 1)}>Sau<NextIcon size={16} /></button>
              </span>
            </nav>
          ) : null}
          <p className="of-note">Dữ liệu thật từ các lượt soi đã lưu (giữ 7 ngày). Cửa hàng hiển thị bằng mã rút gọn, không có tên. Bill mẫu lấy từ bộ nhớ đệm nên không có ở đây.</p>
        </section>

        {selected ? (
          <Detail key={selected} token={token} id={selected} sellerRef={rows?.find((r) => r.check_id === selected)?.seller_ref ?? null} onDecided={decided} onLogout={onLogout} />
        ) : (
          <aside className="of-detail"><p className="of-soft">Chọn một lượt soi để xem chi tiết.</p></aside>
        )}
      </div>
      {toast ? <div className="of-toast" role="status"><CheckIcon size={16} />{toast}</div> : null}
    </>
  );
}

function Report() {
  return (
    <>
      <header className="of-page-head">
        <h1>Báo cáo đo lường</h1>
        <p>Số thật của lần chạy thử ngày 30/11: 668 bill giả lập, chạy đúng một lần. Các ngưỡng đã chốt từ trước trên một phần dữ liệu khác, không chỉnh lại sau khi thấy kết quả.</p>
      </header>
      <section className="of-table-wrap">
        <div className="of-scroll">
          <table className="of-table of-report">
            <thead><tr><th scope="col">Chỉ số</th><th scope="col" className="num">Kết quả</th><th scope="col">Đánh giá</th></tr></thead>
            <tbody>
              {REPORT_ROWS.map((r) => (
                <tr key={r.what}>
                  <th scope="row">{r.what}</th>
                  <td className="num">{r.value}</td>
                  <td><span className={`of-grade of-grade-${r.grade}`}>{GRADE_LABEL[r.grade]}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="of-note">
          Phạm vi: đọc bill, đối chiếu sổ, kiểm tra mẫu, kết luận theo luật. Pháp y ảnh chưa nằm trong lần chạy thử này.
        </p>
      </section>
    </>
  );
}

// ------------------------------------------------------------------------------------ shell
export function RiskOfficer({ onBack }: { onBack: () => void }) {
  const [session, setSession] = useState<OfficerSession | null>(() => officerSession());
  const [section, setSection] = useState<Section>("queue");

  const logout = useCallback(() => {
    setOfficerSession(null);
    setSession(null);
  }, []);

  if (!session) {
    return <Login onBack={onBack} onDone={(s) => { setOfficerSession(s); setSession(s); }} />;
  }
  return (
    <div className="of-shell">
      <AppHeader wide sub="Chuyên viên rủi ro">
        <span className="hdr-tag">{vi.simulated}</span>
        <span className="hdr-user" title="Tài khoản đang đăng nhập"><UserIcon size={15} />{session.username}</span>
        <button type="button" className="hdr-btn" onClick={onBack}><BackIcon size={16} />Trang người bán</button>
        <button type="button" className="hdr-btn" onClick={logout}><LogoutIcon size={16} />Đăng xuất</button>
      </AppHeader>
      <div className="of-app">
        <aside className="of-side">
          <nav aria-label="Điều hướng bảng chuyên viên">
            <button type="button" aria-current={section === "queue" ? "page" : undefined} onClick={() => setSection("queue")}>
              <InboxIcon size={17} />Hàng chờ xét duyệt
            </button>
            <button type="button" aria-current={section === "report" ? "page" : undefined} onClick={() => setSection("report")}>
              <ChartIcon size={17} />Báo cáo đo lường
            </button>
          </nav>
        </aside>
        <main className="of-main">
          {section === "queue" ? <Queue token={session.token} onLogout={logout} /> : <Report />}
        </main>
      </div>
    </div>
  );
}
