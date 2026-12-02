// Shared UI building blocks.
import { html, useState, useEffect, useRef } from "../vendor/preact-htm.js";
import { CONFIG } from "./config.js";
import { api } from "./api.js";
import { useStore, refresh } from "./store.js";
import { ConflictError, statusTone, fmtAgo } from "./model.js";
import { staffName, setStaffName, onStaffChange } from "./staff.js";

export function useNow(ms = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

// ---------- Toasts ----------
let toasts = [];
let nextId = 0;
const toastListeners = new Set();
const emitToasts = () => toastListeners.forEach((f) => f());

export function toast(text, tone = "ok", ms = tone === "ok" ? 3500 : 9000) {
  const id = ++nextId;
  toasts = [...toasts, { id, text, tone }];
  emitToasts();
  setTimeout(() => {
    toasts = toasts.filter((t) => t.id !== id);
    emitToasts();
  }, ms);
}

export function Toasts() {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    toastListeners.add(f);
    return () => toastListeners.delete(f);
  }, []);
  return html`<div class="toasts" role="status" aria-live="polite">
    ${toasts.map((t) => html`<div key=${t.id} class=${"toast " + t.tone}>${t.text}</div>`)}
  </div>`;
}

// Runs an action, shows success / warnings / errors. Returns true on success.
export async function perform(fn, success) {
  try {
    const r = await fn();
    if (success) toast(success, "ok");
    for (const w of r?.warnings || []) toast(w, "warn", 12000);
    return true;
  } catch (e) {
    console.error(e);
    toast(e.message || String(e), e instanceof ConflictError ? "warn" : "error");
    return false;
  }
}

export function ActionButton({ onClick, children, tone = "primary", size = "", disabled, success, onDone, title }) {
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);
  const click = async () => {
    if (busy || disabled) return;
    setBusy(true);
    const ok = await perform(onClick, success);
    if (alive.current) setBusy(false);
    if (ok && onDone) onDone();
  };
  return html`<button type="button" class=${`btn ${tone} ${size}`} disabled=${disabled || busy} aria-busy=${busy} onClick=${click} title=${title}>
    ${busy ? html`<span class="spinner" aria-hidden="true"></span>` : null}${children}
  </button>`;
}

// ---------- Chrome ----------
export function SyncIndicator() {
  const s = useStore();
  const now = useNow(5000);
  if (s.error) {
    return html`<button type="button" class="sync err" onClick=${refresh} title=${s.error}>Not updated – tap to retry</button>`;
  }
  return html`<button type="button" class="sync" onClick=${refresh} title=${s.live ? "Live updates on - tap to refresh now" : "Live updates off - polling. Tap to refresh now"}>
    <span class=${"dot" + (s.syncing ? " busy" : "") + (s.live ? "" : " offline")} aria-hidden="true"></span>
    ${s.lastSync ? `Updated ${fmtAgo(s.lastSync, now)}` : "Loading…"}
  </button>`;
}

function TestBanner() {
  const notes = [];
  if (CONFIG.emailMode === "redirect") notes.push(`emails go only to ${CONFIG.emailRedirectTo || "the test address"}`);
  if (CONFIG.emailMode === "off") notes.push("emails are switched off");
  return notes.length ? html`<div class="banner test">Test mode: ${notes.join(" · ")}</div>` : null;
}

// "Who is working" on a shared tablet - recorded with every action this device makes.
let staffCache = null;
export function StaffPicker() {
  const [name, setName] = useState(staffName());
  const [list, setList] = useState(staffCache || []);
  useEffect(() => onStaffChange(() => setName(staffName())), []);
  useEffect(() => {
    if (staffCache) return;
    api("/api/staff").then((r) => { staffCache = r.map((x) => x.name); setList(staffCache); }).catch(() => {});
  }, []);
  if (!list.length && !name) return null;
  return html`<label class="staff-picker small">
    <span class="muted">Working:</span>
    <select value=${name} onChange=${(e) => setStaffName(e.target.value)}>
      <option value="">— choose your name —</option>
      ${[...new Set([...list, ...(name ? [name] : [])])].map((n) => html`<option value=${n}>${n}</option>`)}
    </select>
  </label>`;
}

export function TopBar({ title, back, children }) {
  return html`<header class="topbar">
      <div class="tb-left">
        <a class="tb-back" href=${back || "#/"} aria-label=${back ? "Back" : "Home"}>${back ? "‹" : "⌂"}</a>
        <h1>${title}</h1>
      </div>
      <div class="tb-right">${children}<${SyncIndicator} /></div>
    </header>
    <${TestBanner} />`;
}

export function LoadError() {
  const s = useStore();
  return !s.loaded && s.error
    ? html`<div class="banner error">Could not load data: ${s.error} <button type="button" class="btn sm ghost" onClick=${refresh}>Retry</button></div>`
    : null;
}

// ---------- Bits ----------
export const StatusChip = ({ status }) =>
  html`<span class=${"chip t-" + statusTone(status)}>${status || "No status"}</span>`;

export const Kpis = ({ items }) => html`<div class="kpis">
  ${items.map((k) => html`<div key=${k.label} class=${"kpi" + (k.tone ? " t-" + k.tone : "")}>
    <span class="kpi-v">${k.value}</span><span class="kpi-l">${k.label}</span>
  </div>`)}
</div>`;

export function Segmented({ label, options, value, onChange }) {
  return html`<fieldset class="seg">
    <legend>${label}</legend>
    <div class="seg-opts">
      ${options.map((o) => {
        const on = value != null && String(o) === String(value);
        return html`<button type="button" key=${o} class=${"seg-opt" + (on ? " on" : "")} aria-pressed=${on} onClick=${() => onChange(o)}>${o}</button>`;
      })}
    </div>
  </fieldset>`;
}

export function Modal({ title, onClose, wide, children }) {
  useEffect(() => {
    const k = (e) => e.key === "Escape" && onClose();
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [onClose]);
  return html`<div class="modal-bg" onClick=${(e) => e.target === e.currentTarget && onClose()}>
    <div class=${"modal" + (wide ? " wide" : "")} role="dialog" aria-modal="true" aria-label=${title}>
      <div class="modal-head"><h2>${title}</h2><button type="button" class="icon-btn" onClick=${onClose} aria-label="Close">✕</button></div>
      <div class="modal-body">${children}</div>
    </div>
  </div>`;
}

export const Fact = ({ label, children }) =>
  children ? html`<div class="fact"><dt>${label}</dt><dd>${children}</dd></div>` : null;

// Remembered per device (e.g. the gate a tablet is mounted at). Storage may be unavailable.
export const local = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch {} },
};
