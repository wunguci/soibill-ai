// Officer session: the token and the username, kept only for this tab (sessionStorage), never in the URL or the logs.
// The token expires on the server after eight hours; a 401 from any officer route clears the session.
const TOKEN_KEY = "soibill.officer_token";
const USER_KEY = "soibill.officer_user";

export interface OfficerSession {
  token: string;
  username: string;
}

export function officerSession(): OfficerSession | null {
  try {
    const token = sessionStorage.getItem(TOKEN_KEY);
    const username = sessionStorage.getItem(USER_KEY);
    return token && username ? { token, username } : null;
  } catch {
    return null;
  }
}

export function setOfficerSession(session: OfficerSession | null): void {
  try {
    if (session) {
      sessionStorage.setItem(TOKEN_KEY, session.token);
      sessionStorage.setItem(USER_KEY, session.username);
    } else {
      sessionStorage.removeItem(TOKEN_KEY);
      sessionStorage.removeItem(USER_KEY);
    }
  } catch {
    /* storage blocked: the sign-in lasts until the page is reloaded */
  }
}
