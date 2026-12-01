// Bảng chuyên viên: đăng nhập bằng mã chuyên viên, hàng chờ xét duyệt từ các lượt soi đã lưu, chi tiết một lượt
// soi, ghi quyết định, và báo cáo đo lường (số thật của lần chạy tập test ngày 30/11).
// Hàng chờ chỉ có lượt soi do người dùng tự tải ảnh lên: kết quả bill mẫu lấy từ bộ nhớ đệm nên không có ở đây.
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  OfficerError, officerCheck, officerDecide, officerLogin, officerQueue,
  type Decision, type OfficerCheck, type QueueRow,
} from "../api/officerApi";
import { AppHeader } from "../components/AppHeader";
import { vi } from "../i18n/vi";
import { formatVnd } from "../lib/amount";
import { shortTime } from "../lib/history";
import {
  DECISION_LABEL, FILTER_LABEL, FILTER_ORDER, consistencyLabel, countByFilter, forensicsLabel, ledgerLabel, toCsv,
  visibleRows, type Filter,
} from "../lib/officer";
import { riskText } from "../lib/status";
import { officerToken, setOfficerToken } from "../state/officerSession";

type Section = "queue" | "report";

type Grade = "ok" | "miss" | "limit" | "note";
const GRADE_LABEL: Record<Grade, string> = { ok: "Đạt", miss: "Chưa đạt", limit: "Hạn chế", note: "Ghi nhận" };
const REPORT_ROWS: ReadonlyArray<{ what: string; value: string; grade: Grade }> = [
  { what: "Bill thật có sổ, kết luận \"Đã nhận tiền\"", value: "363/363", grade: "ok" },
  { what: "Bill sửa số tiền, có sổ, bị nghi sửa", value: "54/54", grade: "ok" },
  { what: "Bill sửa số tiền, không có sổ, bị nghi sửa", value: "0/54", grade: "limit" },
  { what: "Bill thật bị nghi sửa khi không có sổ", value: "1/363", grade: "note" },
  { what: "Giá trị bịa khi đọc bill thật", value: "0/3197", grade: "ok" },
  { what: "Đọc đúng người gửi / người nhận, Ngân hàng Lúa", value: "78,4% / 76,4%", grade: "miss" },
  { what: "30 ca chèn lệnh: cùng kết luận với ảnh gốc", value: "30/30", grade: "ok" },
  { what: "30 ca chèn lệnh: giữ nguyên chín trường", value: "18/30", grade: "miss" },
  { what: "Độ trễ đọc bill khi ấm, p95 (mục tiêu 2,5 giây)", value: "3,7 giây", grade: "miss" },
];

function errorText(e: unknown): string {
  if (e instanceof OfficerError) {
    if (e.code === "SERVICE_UNAVAILABLE") return "Bảng chuyên viên chưa được bật trên máy chủ (chưa đặt mã chuyên viên).";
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

// ------------------------------------------------------------------------------------ sign in
function Login({ onDone, onBack }: { onDone: (token: string) => void; onBack: () => void }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!code.trim()) return;
    setBusy(true);
    setError("");
    try {
      onDone(await officerLogin(code.trim()));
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
        <button type="button" className="hdr-btn" onClick={onBack}>Trang người bán</button>
      </AppHeader>
      <div className="ol-page">
      <form className="ol-box" onSubmit={(e) => void submit(e)}>
        <h1>Đăng nhập chuyên viên</h1>
        <p>Đăng nhập để xem các lượt soi bị đánh dấu.</p>
        <label htmlFor="officer-code">Mã chuyên viên</label>
        <input
          id="officer-code" type="password" autoComplete="off" value={code} maxLength={128}
          onChange={(e) => setCode(e.target.value)} aria-describedby="officer-help"
        />
        <span id="officer-help" className="ol-help">Mã do nhóm cấp, dùng chung và có hạn. Bản demo, không có tài khoản riêng.</span>
        {error ? <p className="ol-error" role="alert">{error}</p> : null}
        <div className="ol-actions">
          <button type="submit" className="of-btn of-btn-dark" disabled={busy || !code.trim()}>
            {busy ? "Đang đăng nhập" : "Đăng nhập"}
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
}: { token: string; id: string; sellerRef: string | null; onDecided: (id: string, d: Decision) => void; onLogout: () => void }) {
  const [data, setData] = useState<OfficerCheck | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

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
      await officerDecide(token, id, d);
      setData((cur) => (cur ? { ...cur, officer_decision: d } : cur));
      onDecided(id, d);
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
  const layers: Array<[string, string]> = [
    ["Đọc bill", `${data.pipeline.reader.read_fields}/${data.pipeline.reader.total_fields} trường đọc được`],
    ["Đối soát sổ", ledgerLabel(data.ledger.status, data.ledger.mismatched_fields)
      + (data.ledger.mismatched_fields.length ? `: ${names(data.ledger.mismatched_fields)}` : "")],
    ["Nhất quán mẫu", data.pipeline.consistency.applicable_count > 0
      ? `Đạt ${data.pipeline.consistency.passed_count}/${data.pipeline.consistency.applicable_count} luật`
      + (failed.length ? `. Chưa đạt: ${failed.map((c) => c.rule).join(", ")}` : "") : "Chưa kiểm tra"],
    ["Pháp y ảnh", forensicsLabel({
      forensics_state: data.forensics_state,
      forensics_above: data.forensics.image_above_threshold,
    })],
    ["Kết luận", `${data.verdict_vi}. Mức rủi ro ${riskText(data.risk_level)}. Luật cứng: ${hard.length ? hard.join(", ") : "không áp dụng"}`],
  ];

  return (
    <aside className="of-detail" aria-label="Chi tiết lượt soi">
      <div className="of-detail-head">
        <span className="of-id">{data.check_id}</span>
        <span className="of-soft">{shortTime(data.created_at)}</span>
      </div>
      <h2>{data.verdict_vi}</h2>
      <p className="of-soft">Cửa hàng (mã rút gọn): <span className="of-mono">{sellerRef ?? "không có"}</span></p>

      {data.forensics.image_url ? (
        <a className="of-image" href={data.forensics.image_url} target="_blank" rel="noopener noreferrer" aria-label="Mở ảnh bill trong tab mới">
          <span className="thumb-wrap">
            <img className="thumb" src={data.forensics.image_url} alt="Ảnh bill của lượt soi" />
            {data.forensics.heatmap_url ? <img className="heat" src={data.forensics.heatmap_url} alt="" aria-hidden="true" /> : null}
          </span>
        </a>
      ) : <p className="of-soft">Ảnh không còn (đã xóa hoặc hết hạn).</p>}
      {data.forensics.heatmap_url ? <p className="of-soft">{vi.evidence.forensics.heatLegend}</p> : null}

      <h3>Các lớp kiểm tra</h3>
      <dl className="of-layers">
        {layers.map(([k, v]) => (
          <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
        ))}
      </dl>

      <h3>Từng trường so với sổ</h3>
      <table className="of-fields">
        <thead><tr><th scope="col">Trường</th><th scope="col">Trên ảnh</th><th scope="col">Trong sổ</th><th scope="col">So sánh</th></tr></thead>
        <tbody>
          {data.fields.map((f) => (
            <tr key={f.name} data-check={f.ledger_check}>
              <th scope="row">{vi.fieldNames[f.name] ?? f.name}</th>
              <td>{f.value ?? "—"}</td>
              <td>{f.ledger_value ?? "—"}</td>
              <td>{vi.ledgerCheck[f.ledger_check] ?? f.ledger_check}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>Quyết định</h3>
      {data.officer_decision ? <p className="of-decided" role="status">{DECISION_LABEL[data.officer_decision]}</p> : <p className="of-soft">Chưa xử lý.</p>}
      <div className="of-actions">
        <button type="button" className="of-btn of-btn-dark" disabled={busy} onClick={() => void decide("confirmed")}>Xác nhận có sửa</button>
        <button type="button" className="of-btn" disabled={busy} onClick={() => void decide("rejected")}>Không phải sửa</button>
      </div>
      <p className="of-soft">Quyết định được ghi vào lượt soi. Hệ thống không tự khóa tài khoản và không tự gửi cảnh báo.</p>
    </aside>
  );
}

function Queue({ token, onLogout }: { token: string; onLogout: () => void }) {
  const [rows, setRows] = useState<QueueRow[] | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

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
  const shown = useMemo(() => visibleRows(rows ?? [], filter, query), [rows, filter, query]);

  function decided(id: string, d: Decision) {
    setRows((cur) => (cur ? cur.map((r) => (r.check_id === id ? { ...r, decision: d } : r)) : cur));
  }

  return (
    <>
      <header className="of-page-head">
        <h1>Hàng chờ xét duyệt</h1>
        <p>Các lượt soi bị đánh dấu (chưa thấy tiền, nghi sửa, hoặc lệch mẫu). Hệ thống không tự khóa tài khoản; chuyên viên quyết định.</p>
      </header>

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
              <input type="search" placeholder="Tìm mã lượt soi hoặc mã cửa hàng" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
            <button type="button" className="of-btn" onClick={load}>Làm mới</button>
            <button type="button" className="of-btn" disabled={shown.length === 0} onClick={() => download("hang-cho.csv", toCsv(shown))}>Xuất CSV</button>
          </div>
          {error ? <p className="ol-error" role="alert">{error}</p> : null}
          <div className="of-scroll">
            <table className="of-table">
              <thead>
                <tr>
                  <th scope="col">Thời gian</th>
                  <th scope="col">Mã lượt soi</th>
                  <th scope="col" className="num">Số tiền</th>
                  <th scope="col">Đối soát</th>
                  <th scope="col">Kiểm tra</th>
                  <th scope="col">Kết luận</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr
                    key={r.check_id} tabIndex={0} data-selected={r.check_id === selected}
                    onClick={() => setSelected(r.check_id)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(r.check_id); } }}
                  >
                    <td className="of-time">{shortTime(r.created_at)}</td>
                    <td className="of-mono">{r.check_id}</td>
                    <td className="num">{r.amount_vnd === null ? "—" : formatVnd(r.amount_vnd)}</td>
                    <td><span className={`of-state of-state-${r.ledger_status}`}>{ledgerLabel(r.ledger_status, r.ledger_mismatched)}</span></td>
                    <td className="of-wrap">
                      <div>Mẫu: {consistencyLabel(r)}</div>
                      <div className="of-soft">Pháp y: {forensicsLabel(r)}</div>
                    </td>
                    <td className="of-wrap">
                      <div><span className={`of-verdict of-verdict-${r.verdict}`}>{r.verdict_vi}</span></div>
                      <div className="of-soft">{r.decision ? (r.decision === "confirmed" ? "Đã xác nhận: có sửa" : "Đã xác nhận: không phải sửa") : "Chưa xử lý"}</div>
                    </td>
                  </tr>
                ))}
                {rows !== null && shown.length === 0 ? (
                  <tr><td colSpan={6} className="of-empty">
                    {rows.length === 0
                      ? "Chưa có lượt soi nào bị đánh dấu. Lượt soi bill do người dùng tự tải lên sẽ hiện ở đây."
                      : "Không có lượt soi nào khớp bộ lọc."}
                  </td></tr>
                ) : null}
                {rows === null && !error ? <tr><td colSpan={6} className="of-empty">Đang tải…</td></tr> : null}
              </tbody>
            </table>
          </div>
          <p className="of-note">Dữ liệu thật từ các lượt soi đã lưu (giữ 7 ngày). Cửa hàng hiển thị bằng mã rút gọn, không có tên. Bill mẫu lấy từ bộ nhớ đệm nên không có ở đây.</p>
        </section>

        {selected ? (
          <Detail key={selected} token={token} id={selected} sellerRef={rows?.find((r) => r.check_id === selected)?.seller_ref ?? null} onDecided={decided} onLogout={onLogout} />
        ) : (
          <aside className="of-detail"><p className="of-soft">Chọn một lượt soi để xem chi tiết.</p></aside>
        )}
      </div>
    </>
  );
}

function Report() {
  return (
    <>
      <header className="of-page-head">
        <h1>Báo cáo đo lường</h1>
        <p>Số thật của lần chạy tập test ngày 30/11: 668 bill, chạy một lần, ngưỡng đã khóa trước trên tập kiểm định.</p>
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
          Phạm vi: đọc bill, đối soát sổ, kiểm tra mẫu, hợp nhất theo luật. Mô hình pháp y ảnh chưa chạy trên tập test.
          Chi tiết: data/metrics/test-report.md.
        </p>
      </section>
    </>
  );
}

// ------------------------------------------------------------------------------------ shell
export function RiskOfficer({ onBack }: { onBack: () => void }) {
  const [token, setToken] = useState<string | null>(() => officerToken());
  const [section, setSection] = useState<Section>("queue");

  const logout = useCallback(() => {
    setOfficerToken(null);
    setToken(null);
  }, []);

  if (!token) {
    return <Login onBack={onBack} onDone={(t) => { setOfficerToken(t); setToken(t); }} />;
  }
  return (
    <div className="of-shell">
      <AppHeader wide sub="Chuyên viên rủi ro">
        <span className="hdr-tag">{vi.simulated}</span>
        <button type="button" className="hdr-btn" onClick={onBack}>Trang người bán</button>
        <button type="button" className="hdr-btn" onClick={logout}>Đăng xuất</button>
      </AppHeader>
      <div className="of-app">
        <aside className="of-side">
          <nav aria-label="Điều hướng bảng chuyên viên">
            <button type="button" aria-current={section === "queue" ? "page" : undefined} onClick={() => setSection("queue")}>Hàng chờ xét duyệt</button>
            <button type="button" aria-current={section === "report" ? "page" : undefined} onClick={() => setSection("report")}>Báo cáo đo lường</button>
          </nav>
        </aside>
        <main className="of-main">
          {section === "queue" ? <Queue token={token} onLogout={logout} /> : <Report />}
        </main>
      </div>
    </div>
  );
}
