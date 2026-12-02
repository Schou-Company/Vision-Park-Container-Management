// Keycloak sign-in: OpenID Connect authorization code flow with PKCE, no library needed.
// Tokens live in localStorage so shared tablets stay signed in across browser restarts
// (session length is set in Keycloak - see deploy/ubuntu.md).

const STORE = "vp.oidc";
const PENDING = "vp.oidc.pending";

let cfg = null; // { issuer, clientId, scope, authDisabled }
let meta = null; // OIDC discovery document
let tokens = null; // { access_token, refresh_token, id_token, expires_at, refresh_expires_at }
let me = null; // { username, name, email, roles }
let refreshing = null;

const b64url = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const randomString = (n = 48) => b64url(crypto.getRandomValues(new Uint8Array(n)));
const redirectUri = () => location.origin + location.pathname;
const now = () => Math.floor(Date.now() / 1000);

function load() {
  try { tokens = JSON.parse(localStorage.getItem(STORE)) || null; } catch { tokens = null; }
}
function save(t) {
  const n = now();
  tokens = {
    access_token: t.access_token,
    refresh_token: t.refresh_token || tokens?.refresh_token,
    id_token: t.id_token || tokens?.id_token,
    expires_at: n + (t.expires_in || 300),
    refresh_expires_at: t.refresh_expires_in ? n + t.refresh_expires_in : (t.refresh_expires_in === 0 ? n + 3650 * 86400 : tokens?.refresh_expires_at),
  };
  try { localStorage.setItem(STORE, JSON.stringify(tokens)); } catch {}
}
function clear() {
  tokens = null;
  try { localStorage.removeItem(STORE); } catch {}
}

async function tokenRequest(params) {
  const res = await fetch(meta.token_endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: cfg.clientId, ...params }),
  });
  if (!res.ok) {
    const e = new Error(`Sign-in failed (${res.status})`);
    e.status = res.status;
    throw e;
  }
  return res.json();
}

// Call once at start-up. Returns true when signed in.
export async function initAuth() {
  cfg = await (await fetch("api/auth-config")).json();
  if (cfg.authDisabled) {
    me = await (await fetch("api/me")).json();
    return true;
  }
  if (!cfg.issuer) throw new Error("KEYCLOAK_ISSUER is not configured on the server.");
  meta = await (await fetch(`${cfg.issuer}/.well-known/openid-configuration`)).json();
  load();

  // Coming back from Keycloak?
  const q = new URLSearchParams(location.search);
  if (q.has("code") && q.has("state")) {
    const pending = JSON.parse(sessionStorage.getItem(PENDING) || "null");
    sessionStorage.removeItem(PENDING);
    history.replaceState(null, "", redirectUri() + (pending?.hash || ""));
    if (!pending || pending.state !== q.get("state")) throw new Error("Sign-in state mismatch - please try again.");
    save(await tokenRequest({ grant_type: "authorization_code", code: q.get("code"), redirect_uri: redirectUri(), code_verifier: pending.verifier }));
  } else if (q.has("error")) {
    history.replaceState(null, "", redirectUri());
    throw new Error(q.get("error_description") || q.get("error"));
  }
  if (!tokens) return false;
  try {
    await getToken();
    me = await (await fetch("api/me", { headers: { Authorization: `Bearer ${tokens.access_token}` } })).json();
    return Boolean(me?.username);
  } catch {
    clear();
    return false;
  }
}

export async function signIn() {
  const verifier = randomString();
  const state = randomString(16);
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  sessionStorage.setItem(PENDING, JSON.stringify({ verifier, state, hash: location.hash }));
  const p = new URLSearchParams({
    client_id: cfg.clientId, response_type: "code", redirect_uri: redirectUri(), scope: cfg.scope || "openid profile email",
    state, code_challenge: challenge, code_challenge_method: "S256",
  });
  location.assign(`${meta.authorization_endpoint}?${p}`);
  return new Promise(() => {}); // navigating away
}

export function signOut() {
  if (cfg?.authDisabled) return location.reload();
  const idToken = tokens?.id_token;
  clear();
  const p = new URLSearchParams({ client_id: cfg.clientId, post_logout_redirect_uri: redirectUri() });
  if (idToken) p.set("id_token_hint", idToken);
  location.assign(meta.end_session_endpoint ? `${meta.end_session_endpoint}?${p}` : redirectUri());
}

// A valid access token (refreshed when it is about to expire). null in dev mode.
export async function getToken() {
  if (cfg?.authDisabled) return null;
  if (!tokens) return signIn();
  if (tokens.expires_at - now() > 30) return tokens.access_token;
  if (!tokens.refresh_token || (tokens.refresh_expires_at && tokens.refresh_expires_at <= now())) return signIn();
  refreshing ??= tokenRequest({ grant_type: "refresh_token", refresh_token: tokens.refresh_token })
    .then((t) => { save(t); return tokens.access_token; })
    .catch((e) => { if (e.status === 400 || e.status === 401) { clear(); return signIn(); } throw e; })
    .finally(() => { refreshing = null; });
  return refreshing;
}

export const user = () => me;
export const userName = () => me?.name || me?.username || "";
export const userEmail = () => me?.email || "";
export const hasRole = (...roles) => roles.some((r) => me?.roles?.includes(r));
