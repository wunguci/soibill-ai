// Officer token: kept only for this tab (sessionStorage), never in the URL or the logs. It expires on the server
// after eight hours; a 401 from any officer route clears it.
const KEY = "soibill.officer_token";

export function officerToken(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function setOfficerToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(KEY, token);
    else sessionStorage.removeItem(KEY);
  } catch {
    /* storage blocked: the sign-in lasts until the page is reloaded */
  }
}
