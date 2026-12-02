// Calls to our own server (/api/...). Replaces the old SharePoint/Graph access.
import { getToken, signIn } from "./auth.js";
import { ConflictError } from "./model.js";
import { staffName } from "./staff.js";

export async function api(path, { method = "GET", body, raw = false, signal, form } = {}) {
  const token = await getToken();
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const who = staffName();
  if (who) headers["X-Staff-Name"] = encodeURIComponent(who);
  let res;
  try {
    res = await fetch(path.replace(/^\//, ""), {
      method, headers, signal,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new Error("No connection to the server - check the network.");
  }
  if (res.status === 401) {
    await signIn();
  }
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d) => d.msg).join("; ") : msg;
    } catch {}
    const err = res.status === 409 ? new ConflictError(msg) : new Error(msg);
    err.status = res.status;
    throw err;
  }
  if (raw) return res;
  return res.status === 204 ? null : res.json();
}

// Download a protected file (PDF, CSV) and open / save it.
export async function openFile(path, filename) {
  const res = await api(path, { raw: true });
  const url = URL.createObjectURL(await res.blob());
  if (filename) {
    const a = Object.assign(document.createElement("a"), { href: url, download: filename });
    a.click();
  } else {
    window.open(url, "_blank", "noopener");
  }
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
