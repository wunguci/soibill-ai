// "Bảng chuyên viên": hàng chờ xét duyệt, radar nhóm bill bị đánh dấu, báo cáo đo lường.
// Hàng chờ và radar là DỮ LIỆU MINH HỌA (không có route liệt kê trong hệ thống, pháp y chưa chạy).
// Báo cáo đo lường là số thật của lần chạy tập test ngày 30/11 (data/metrics/test-report.md).
import { useMemo, useState } from "react";
import { LogoIcon } from "../components/Icons";
import { formatVnd } from "../lib/amount";
import {
  DECISION_LABEL, LEDGER_LABEL, SAMPLE_CLUSTERS, SAMPLE_QUEUE, VERDICT_LABEL, countByFilter, toCsv, visibleItems,
  type Decision, type Filter, type LayerLine, type QueueItem,
} from "../lib/officer";

type Section = "queue" | "radar" | "report";

const NAV: ReadonlyArray<{ key: Section; label: string }> = [
  { key: "queue", label: "Hàng chờ xét duyệt" },
  { key: "radar", label: "Radar nhóm bill" },
  { key: "report", label: "Báo cáo đo lường" },
];

const STATS: ReadonlyArray<{ key: Filter; label: string; tone: string }> = [
  { key: "all", label: "Cần xem", tone: "neutral" },
  { key: "edited", label: "Dấu hiệu sửa", tone: "bad" },
  { key: "not_found", label: "Chưa thấy tiền", tone: "warn" },
  { key: "no_ledger", label: "Không có sổ", tone: "info" },
];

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

function initials(shop: string): string {
  return shop.split(" ").filter(Boolean).slice(-2).map((w) => w[0]?.toUpperCase() ?? "").join("");
}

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

function PageHead({ title, sub }: { title: string; sub: string }) {
  return (
    <header className="of-page-head">
      <h1>{title}</h1>
      <p>{sub}</p>
    </header>
  );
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
      <PageHead
        title="Hàng chờ xét duyệt"
        sub="Ảnh bị đánh dấu trong 24 giờ qua. Hệ thống không tự khóa tài khoản; chuyên viên quyết định."
      />

      <div role="group" aria-label="Lọc theo kết luận" className="of-stats">
        {STATS.map((s) => (
          <button
            key={s.key} type="button" aria-pressed={filter === s.key} data-tone={s.tone} className="of-stat"
            onClick={() => setFilter(s.key)}
          >
            <span className="of-stat-n">{counts[s.key]}</span>
            <span className="of-stat-l">{s.label}</span>
          </button>
        ))}
      </div>

      <div className="of-split">
        <section className="of-card of-table-card" aria-label="Danh sách lượt soi">
          <div className="of-toolbar">
            <label className="of-search">
              <span className="sr-only">Tìm cửa hàng hoặc mã kiểm tra</span>
              <input
                type="search" placeholder="Tìm cửa hàng hoặc mã kiểm tra" value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <button type="button" className="of-btn" onClick={() => download("hang-cho.csv", toCsv(rows))}>
              Xuất CSV
            </button>
          </div>
          <div className="of-scroll">
            <table className="of-table">
              <thead>
                <tr>
                  <th scope="col">Thời gian</th>
                  <th scope="col">Cửa hàng</th>
                  <th scope="col" className="num">Số tiền</th>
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
                    <td className="of-time">{it.time}</td>
                    <td>
                      <span className="of-shop">
                        <span className="of-shop-avatar" aria-hidden="true">{initials(it.shop)}</span>
                        <span>{it.shop}</span>
                      </span>
                    </td>
                    <td className="num of-money">{formatVnd(it.amount)}</td>
                    <td>
                      <span className={`of-ledger of-ledger-${it.ledger}`}>
                        <span className="of-dot" aria-hidden="true" />
                        {LEDGER_LABEL[it.ledger]}
                      </span>
                    </td>
                    <td className={it.template.startsWith("Lệch") ? "of-bad-text" : "of-soft"}>{it.template}</td>
                    <td>
                      <span className={`of-pill ${it.verdict === "edited" ? "of-pill-bad" : "of-pill-warn"}`}>
                        {VERDICT_LABEL[it.verdict]}
                      </span>
                    </td>
                  </tr>
                ))}
                {rows.length === 0 ? (
                  <tr><td colSpan={6} className="of-empty">Không có lượt soi nào khớp bộ lọc.</td></tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <p className="of-note">
            Dữ liệu minh họa · thương hiệu và cửa hàng giả lập · kiểm tra ảnh (pháp y) chưa chạy trong sản phẩm
          </p>
        </section>

        {current ? (
          <aside className="of-card of-detail" aria-label="Chi tiết lượt soi">
            <div className="of-detail-top">
              <span className="of-id">{current.checkId}</span>
              <span className={`of-pill ${current.verdict === "edited" ? "of-pill-bad" : "of-pill-warn"}`}>
                {VERDICT_LABEL[current.verdict]}
              </span>
            </div>
            <h2>{current.shop}</h2>

            <div className="of-bill">
              <span className="of-bill-brand">Ví Mẫu · Chuyển tiền thành công</span>
              <span className={current.ledger === "mismatch" ? "of-bill-amount of-flag" : "of-bill-amount"}>
                {formatVnd(current.amount)}
              </span>
              <span className="of-bill-meta">{current.txn} · {current.time} · {current.date}</span>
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
                type="button" className="of-btn of-btn-dark"
                onClick={() => setDecisions((d) => ({ ...d, [current.checkId]: "confirmed" }))}
              >
                Xác nhận có sửa
              </button>
              <button
                type="button" className="of-btn"
                onClick={() => setDecisions((d) => ({ ...d, [current.checkId]: "rejected" }))}
              >
                Không phải sửa
              </button>
            </div>
            <button
              type="button" className="of-link"
              onClick={() => setWarned((w) => ({ ...w, [current.checkId]: true }))}
            >
              {warned[current.checkId] ? "Đã ghi nhận yêu cầu gửi cảnh báo (minh họa)" : "Gửi cảnh báo cho cửa hàng"}
            </button>
          </aside>
        ) : null}
      </div>
    </>
  );
}

function RadarView() {
  return (
    <>
      <PageHead
        title="Radar nhóm bill bị đánh dấu"
        sub="Gom ảnh bị đánh dấu theo vân bố cục, phông chữ và dấu vết công cụ. Cụm chỉ là gợi ý, chuyên viên xác nhận trước khi cảnh báo."
      />
      <div className="of-clusters">
        {SAMPLE_CLUSTERS.map((c) => (
          <article key={c.name} className="of-card of-cluster">
            <div className="of-cluster-head">
              <h2>{c.name}</h2>
              <span className="of-soft">từ {c.since}</span>
            </div>
            <p>{c.text}</p>
            <div className="of-cluster-nums">
              <span><strong>{c.images}</strong> ảnh</span>
              <span><strong>{c.shops}</strong> cửa hàng</span>
            </div>
          </article>
        ))}
      </div>
      <p className="of-foot">Dữ liệu minh họa. Chức năng gom cụm chưa có trong sản phẩm.</p>
    </>
  );
}

function ReportView() {
  return (
    <>
      <PageHead
        title="Báo cáo đo lường"
        sub="Số thật của lần chạy tập test ngày 30/11: 668 bill, chạy một lần, ngưỡng đã khóa trước trên tập kiểm định."
      />
      <section className="of-card">
        <div className="of-scroll">
          <table className="of-table of-report">
            <thead>
              <tr>
                <th scope="col">Chỉ số</th>
                <th scope="col" className="num">Kết quả</th>
                <th scope="col">Đánh giá</th>
              </tr>
            </thead>
            <tbody>
              {REPORT_ROWS.map((r) => (
                <tr key={r.what}>
                  <th scope="row">{r.what}</th>
                  <td className="num of-money">{r.value}</td>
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

export function RiskOfficer({ onBack }: { onBack: () => void }) {
  const [section, setSection] = useState<Section>("queue");
  return (
    <div className="of-app">
      <aside className="of-side">
        <div className="of-brand">
          <span className="logo" aria-hidden="true"><LogoIcon size={20} color="#fff" /></span>
          <span className="of-brand-text">
            <strong>SoiBill</strong>
            <span>Bảng chuyên viên</span>
          </span>
        </div>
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
        <div className="of-side-foot">
          <button type="button" className="of-back" onClick={onBack}>← Trang người bán</button>
          <div className="of-user">
            <span className="of-avatar" aria-hidden="true">CV</span>
            <span>Chuyên viên rủi ro<br /><span className="of-soft-light">Dữ liệu minh họa</span></span>
          </div>
        </div>
      </aside>
      <main className="of-main">
        {section === "queue" ? <QueueView /> : section === "radar" ? <RadarView /> : <ReportView />}
      </main>
    </div>
  );
}
