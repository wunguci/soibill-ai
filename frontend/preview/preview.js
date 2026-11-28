"use strict";
const LABELS = {
  RECEIVED: "Đã nhận tiền",
  NOT_FOUND: "Chưa thấy tiền, đừng giao hàng",
  TAMPERED_SUSPECTED: "Ảnh có dấu hiệu sửa",
};

function vnd(n) {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".") + " đ";
}

function reasonFor(s) {
  if (s.expected_verdict === "NOT_FOUND" || s.amount_in_ledger == null) {
    return "Chưa thấy giao dịch " + s.txn_id + " trong sổ";
  }
  if (s.amount_on_image !== s.amount_in_ledger) {
    return "Số tiền trên ảnh " + vnd(s.amount_on_image) + ", trong sổ " + vnd(s.amount_in_ledger);
  }
  return "Sổ có giao dịch " + s.txn_id + ", đúng " + vnd(s.amount_in_ledger);
}

function show(s, btn) {
  document.querySelectorAll("#list button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
  document.getElementById("bill").src = "../public/demo/" + encodeURIComponent(s.file);
  document.getElementById("card").className = "card " + s.expected_verdict;
  document.getElementById("label").textContent = LABELS[s.expected_verdict] || "";
  document.getElementById("reason").textContent = reasonFor(s);
  document.getElementById("result").hidden = false;
}

async function init() {
  const list = document.getElementById("list");
  try {
    const res = await fetch("../public/demo/demo.json");
    if (!res.ok) throw new Error(res.status);
    const data = await res.json();
    data.scenarios.forEach((s, i) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-pressed", "false");
      if (s.file) {
        b.textContent = "Bill mẫu " + (i + 1) + " · " + s.txn_id;
        b.addEventListener("click", () => show(s, b));
      } else {
        b.textContent = "Bill mẫu " + (i + 1) + " · chưa có ảnh";
        b.disabled = true;
      }
      li.appendChild(b);
      list.appendChild(li);
    });
  } catch (e) {
    const li = document.createElement("li");
    li.textContent = "Không tải được dữ liệu mẫu.";
    list.appendChild(li);
  }
}
init();
