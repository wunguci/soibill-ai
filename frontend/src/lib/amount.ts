// Amounts in VND: digits from the bill text, display with dots, and the Vietnamese reading.

const DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"];
const SCALES = ["", "nghìn", "triệu", "tỷ"];
const MAX_DIGITS = 15;

/** Whole VND from a bill or ledger value such as "1.250.000 đ"; null when there is no amount. */
export function parseAmount(value: string | null | undefined): number | null {
  if (typeof value !== "string") return null;
  const digits = value.replace(/\D/g, "");
  if (digits.length === 0 || digits.length > MAX_DIGITS) return null;
  return Number(digits);
}

/** "1.250.000 đ" */
export function formatVnd(amount: number): string {
  return String(Math.trunc(amount)).replace(/\B(?=(\d{3})+(?!\d))/g, ".") + " đ";
}

function readTriple(n: number, full: boolean): string {
  const h = Math.floor(n / 100);
  const t = Math.floor((n % 100) / 10);
  const u = n % 10;
  const out: string[] = [];
  if (full || h > 0) out.push(DIGITS[h], "trăm");
  if (t === 0) {
    if (u > 0) {
      if (full || h > 0) out.push("linh");
      out.push(DIGITS[u]);
    }
  } else if (t === 1) {
    out.push("mười");
    if (u === 5) out.push("lăm");
    else if (u > 0) out.push(DIGITS[u]);
  } else {
    out.push(DIGITS[t], "mươi");
    if (u === 1) out.push("mốt");
    else if (u === 5) out.push("lăm");
    else if (u > 0) out.push(DIGITS[u]);
  }
  return out.join(" ");
}

/** Vietnamese reading of a whole VND amount: 1250000 -> "Một triệu hai trăm năm mươi nghìn đồng". */
export function amountInWords(amount: number): string {
  let n = Math.trunc(Math.abs(amount));
  if (n === 0) return "Không đồng";
  const groups: number[] = [];
  while (n > 0) {
    groups.push(n % 1000);
    n = Math.floor(n / 1000);
  }
  const parts: string[] = [];
  let started = false;
  for (let i = groups.length - 1; i >= 0; i--) {
    const g = groups[i];
    // Beyond "tỷ" the scale repeats: 10^12 is "nghìn tỷ".
    const scale = i < 4 ? SCALES[i] : `${SCALES[i % 3 === 0 ? 3 : i % 3]} tỷ`;
    if (g === 0) continue;
    parts.push(readTriple(g, started));
    if (scale) parts.push(scale);
    started = true;
  }
  const text = parts.join(" ").replace(/\s+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1) + " đồng";
}
