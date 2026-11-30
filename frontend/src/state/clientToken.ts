// Browser-generated Client_Token (192 random bits, base64url), kept in localStorage so the same
// browser can read and delete its own checks. The server stores only its SHA-256.
const KEY = "soibill.client_token";
const JUDGE_KEY = "soibill.judge_code";

function randomToken(): string {
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  let bin = "";
  bytes.forEach((b) => (bin += String.fromCharCode(b)));
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function clientToken(): string {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved && saved.length >= 22 && saved.length <= 128) return saved;
    const fresh = randomToken();
    localStorage.setItem(KEY, fresh);
    return fresh;
  } catch {
    return randomToken(); // storage blocked: one token for this page load
  }
}

/** Judge code: kept only for this tab (sessionStorage), never in the URL or the logs. */
export function judgeCode(): string {
  try {
    return sessionStorage.getItem(JUDGE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setJudgeCode(code: string): void {
  try {
    if (code) sessionStorage.setItem(JUDGE_KEY, code);
    else sessionStorage.removeItem(JUDGE_KEY);
  } catch {
    /* ignore */
  }
}
