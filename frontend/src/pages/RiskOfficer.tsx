// "Bảng chuyên viên": hàng chờ xét duyệt, radar nhóm bill bị đánh dấu, báo cáo đo lường.
// Hàng chờ và radar là DỮ LIỆU MINH HỌA (không có route liệt kê trong hệ thống, pháp y chưa chạy).
// Báo cáo đo lường là số thật của lần chạy tập test ngày 30/11 (data/metrics/test-report.md).
import { useMemo, useState } from "react";
import { formatVnd } from "../lib/amount";
import {
  DECISION_LABEL, LEDGER_LABEL, SAMPLE_CLUSTERS, SAMPLE_QUEUE, VERDICT_LABEL, countByFilter, toCsv, visibleItems,
  type Decision, type Filter, type LayerLine, type QueueItem,
} from "../lib/officer";

type Section = "queue" | "radar" | "report";

const FILTERS: ReadonlyArray<{ key: Filter; label: string }> = [
  { key: "all", label: "Tất cả" },
  { key: "edited", label: "Ảnh có dấu hiệu sửa" },
  { key: "not_found", label: "Chưa thấy tiền" },
  { key: "no_ledger", label: "Không có sổ" },
];

const NAV: ReadonlyArray<{ key: Section; label: string }> = [
  { key: "queue", label: "Hàng chờ xét duyệt" },
  { key: "radar", label: "Radar nhóm bill bị đánh dấu" },
  { key: "report", label: "Báo cáo đo lường" },
];

const REPORT_ROWS: ReadonlyArray<[string, string]> = [
  ["Bill thật có sổ, kết luận \"Đã nhận tiền\"", "363/363"],
  ["Bill sửa số tiền, có sổ, bị nghi sửa", "54/54"],
  ["Bill sửa số tiền, không có sổ, bị nghi sửa", "0/54 (không có sổ thì không bắt được)"],
  ["Bill thật bị nghi sửa khi không có sổ", "1/363"],
  ["Giá trị bịa khi đọc bill thật", "0/3197"],
  ["Đọc đúng người gửi / người nhận (Ngân hàng Lúa)", "78,4% / 76,4%"],
  ["30 ca chèn lệnh: cùng kết luận với ảnh gốc", "30/30"],
  ["30 ca chèn lệnh: giữ nguyên chín trường", "18/30 (chưa đạt mục tiêu)"],
  ["Độ trễ đọc bill khi ấm, p95", "3,7 giây (mục tiêu 2,5 giây, chưa đạt)"],
];

function toneClass(t: LayerLine["tone"]): string {
  return t === "ok" ? "of-ok" : t === "bad" ? "of-bad" : t === "warn" ? "of-warn" : "of-none";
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

function QueueView() {
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string>(SAMPLE_QUEUE[0].checkId);
  const [decisions, setDecisions] = useState<Record<string, Decision>>({});
  const [warned, setWarned] = useState<Record<string, boolean>>({});
  const counts = useMemo(() => countByFilter(SAMPLE_QUEUE), []);
  const rows = useMemo(() => visibleItems(SAMPLE_QUEUE, filter, query), [filter, query]);
  const current: QueueItem | undefined = SAMPLE_QUEUE.find((i) => i.checkId === selected);
  const decision = current ? decisions[current.checkId] : undefined;

  return (
    <>
      <div className="of-head">
        <div>
          <h1>Hàng chờ xét duyệt</h1>
          <p className="small">Ảnh bị đánh dấu trong 24 giờ qua. Hệ thống không tự khóa tài khoản; chuyên viên quyết định.</p>
        </div>
        <div className="of-tools">
          <label className="of-search">
            <span className="sr-only">Tìm cửa hàng hoặc mã kiểm tra</span>
            <input
              type="search" placeholder="Tìm cửa hàng hoặc mã kiểm tra" value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <button type="button" className="btn btn-secondary" onClick={() => download("hang-cho.csv", toCsv(rows))}>
            Xuất CSV
          </button>
        </div>
      </div>

      <div role="group" aria-label="Lọc theo kết luận" className="of-filters">
        {FILTERS.map((f) => (
          <button
            key={f.key} type="button" aria-pressed={filter === f.key} className="of-chip"
            onClick={() => setFilter(f.key)}
          >
            {f.label} · {counts[f.key]}
          </button>
        ))}
      </div>

      <div className="of-split">
        <section className="of-table card">
          <div className="of-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Thời gian</th>
                  <th scope="col">Cửa hàng</th>
                  <th scope="col" className="num">Số tiền trên ảnh</th>
                  <th scope="col">Đối soát</th>
                  <th scope="col">Nhất quán mẫu</th>
                  <th scope="col">Kết luận</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((it) => (
                  <tr
                    key={it.checkId} data-selected={it.checkId === selected} tabIndex={0}
                    onClick={() => setSelected(it.checkId)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(it.checkId); } }}
                  >
                    <td className="num-l">{it.time}</td>
                    <td><strong>{it.shop}</strong></td>
                    <td className="num">{formatVnd(it.amount).replace(" đ", "")}</td>
                    <td className={it.ledger === "mismatch" ? "of-bad-text" : ""}>{LEDGER_LABEL[it.ledger]}</td>
                    <td>{it.template}</td>
                    <td>
                      <span className={`of-pill ${it.verdict === "edited" ? "of-pill-bad" : "of-pill-warn"}`}>
                        {VERDICT_LABEL[it.verdict]}
                      </span>
                    </td>
                  </tr>
                ))}
                {rows.length === 0 ? (
                  <tr><td colSpan={6} className="of-soft">Không có lượt soi nào khớp bộ lọc.</td></tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <p className="of-note">Dữ liệu minh họa · thương hiệu và cửa hàng giả lập · pháp y ảnh chưa chạy trong sản phẩm</p>
        </section>

        {current ? (
          <section className="of-detail card" aria-label="Chi tiết lượt soi">
            <div className="of-detail-head">
              <div>
                <span className="small">{current.checkId} · {current.shop}</span>
                <h2>{VERDICT_LABEL[current.verdict]}</h2>
              </div>
            </div>
            <div className="of-bill">
              <span className="of-bill-brand">Ví Mẫu · Chuyển tiền thành công</span>
              <span className={current.ledger === "mismatch" ? "of-bill-amount of-flag" : "of-bill-amount"}>
                {formatVnd(current.amount)}
              </span>
              <span className="small">{current.txn} · {current.time} · {current.date}</span>
            </div>
            <ol className="of-layers">
              {current.layers.map((l, i) => (
                <li key={l.title}>
                  <span className={`of-num ${toneClass(l.tone)}`}>{i + 1}</span>
                  <div className="of-layer-text">
                    <span className="of-layer-title">{l.title}</span>
                    <span className={l.tone === "bad" ? "of-bad-text" : "of-soft"}>{l.text}</span>
                  </div>
                </li>
              ))}
            </ol>
            <p className="of-summary">{current.summary}</p>
            {decision ? (
              <p className="of-decided" role="status">
                {DECISION_LABEL[decision]} (chỉ lưu trong trang này, chưa ghi vào hệ thống)
              </p>
            ) : null}
            <div className="of-actions">
              <button
                type="button" className="btn btn-dark"
                onClick={() => setDecisions((d) => ({ ...d, [current.checkId]: "confirmed" }))}
              >
                Xác nhận có sửa
              </button>
              <button
                type="button" className="btn btn-secondary"
                onClick={() => setDecisions((d) => ({ ...d, [current.checkId]: "rejected" }))}
              >
                Không phải sửa
              </button>
            </div>
            <button
              type="button" className="linklike of-warn-btn"
              onClick={() => setWarned((w) => ({ ...w, [current.checkId]: true }))}
            >
              {warned[current.checkId] ? "Đã ghi nhận yêu cầu gửi cảnh báo (minh họa)" : "Gửi cảnh báo cho cửa hàng"}
            </button>
          </section>
        ) : null}
      </div>
    </>
  );
}

function RadarView() {
  return (
    <section className="card of-radar">
      <div className="of-head">
        <h1>Radar nhóm bill bị đánh dấu</h1>
        <span className="small">Gom ảnh bị đánh dấu theo vân bố cục, phông chữ và dấu vết công cụ</span>
      </div>
      <div className="of-clusters">
        {SAMPLE_CLUSTERS.map((c) => (
          <div key={c.name} className="of-cluster">
            <div className="of-cluster-head"><strong>{c.name}</strong><span className="small">từ {c.since}</span></div>
            <p>{c.text}</p>
            <span className="of-count">{c.images} ảnh · {c.shops} cửa hàng</span>
          </div>
        ))}
      </div>
      <p className="of-note">Dữ liệu minh họa · cụm chỉ là gợi ý, chuyên viên xác nhận trước khi cảnh báo. Chức năng gom cụm chưa có trong sản phẩm.</p>
    </section>
  );
}

function ReportView() {
  return (
    <section className="card of-radar">
      <div className="of-head">
        <h1>Báo cáo đo lường</h1>
        <span className="small">Số thật của lần chạy tập test ngày 30/11 (668 bill, một lần, ngưỡng khóa trước trên tập kiểm định)</span>
      </div>
      <div className="of-scroll">
        <table>
          <tbody>
            {REPORT_ROWS.map(([k, v]) => (
              <tr key={k}><th scope="row">{k}</th><td className="num-l">{v}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="of-note">
        Phạm vi: đọc bill, đối soát sổ, kiểm tra mẫu, hợp nhất theo luật. Mô hình pháp y ảnh chưa chạy trên tập test.
        Chi tiết: data/metrics/test-report.md.
      </p>
    </section>
  );
}

export function RiskOfficer() {
  const [section, setSection] = useState<Section>("queue");
  return (
    <div className="of-shell">
      <aside className="of-side">
        <nav aria-label="Điều hướng bảng chuyên viên">
          {NAV.map((n) => (
            <button
              key={n.key} type="button" aria-current={section === n.key ? "page" : undefined}
              onClick={() => setSection(n.key)}
            >
              {n.label}
            </button>
          ))}
        </nav>
        <div className="of-user">
          <span className="of-avatar" aria-hidden="true">CV</span>
          <span>Chuyên viên rủi ro<br /><span className="of-soft-light">Minh họa</span></span>
        </div>
      </aside>
      <div className="of-main">
        {section === "queue" ? <QueueView /> : section === "radar" ? <RadarView /> : <ReportView />}
      </div>
    </div>
  );
}
