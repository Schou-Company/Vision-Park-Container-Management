// Statuses, field names and small helpers shared by every view.

// Container statuses, exactly as stored in SharePoint.
export const S = {
  REQUESTED_TRANSFER: "Requested transfer",
  EMPTIED: "Emptied",
  READY: "Ready",
  DRIVING_TO: "Driving to gate",
  DRIVING_FROM: "Driving from gate",
  PAUSED: "Emptying paused",
  BEING_EMPTIED: "Being emptied",
  PLACED: "Placed at gate",
  RETURNED: "Dropped for empty return",
};

// status_id values written by the Power App (also used as sort order).
// "3" for Ready is inferred: it is the only unused number and sorts Ready where the driver view expects it.
export const SID = {
  [S.REQUESTED_TRANSFER]: "1",
  [S.EMPTIED]: "2",
  [S.READY]: "3",
  [S.DRIVING_TO]: "4",
  [S.DRIVING_FROM]: "5",
  [S.PAUSED]: "6",
  [S.BEING_EMPTIED]: "7",
  [S.PLACED]: "8",
  [S.RETURNED]: "9",
};

// Gate statuses, exactly as stored in SharePoint.
export const G = {
  EMPTY: "empty",
  DRIVING_TO: "driving to gate",
  OCCUPIED: "occupied",
  BEING_EMPTIED: "Being emptied",
  READY_PICKUP: "Ready for pickup",
  BLOCKED: "BLOCKED",
};

export const CONTAINER_FIELDS = [
  "Title", "container_number", "status", "status_id", "requested_gate", "gate", "forwarder",
  "dropped_by_forwarder", "driving_to_gate", "placed_at_gate", "requested_transfer",
  "started_emptying", "started_emptying_user", "emptying_paused", "emptying_resumed",
  "finished_emptying", "finished_emptying_user", "picked_from_gate", "dropped_for_return",
  "number_of_people", "loading_type", "emptying_method", "incoming_notes", "original_email_id",
];
export const GATE_FIELDS = ["Title", "area", "gate_status", "container", "timestamp", "comment"];

// Containers physically at (or heading to) a gate, as the Gate view lists them.
export const GATE_VIEW_STATUSES = [S.DRIVING_TO, S.PLACED, S.BEING_EMPTIED, S.PAUSED, S.EMPTIED];
export const AT_GATE_STATUSES = [S.PLACED, S.BEING_EMPTIED, S.PAUSED, S.EMPTIED];

export class ConflictError extends Error {}

// Power Fx text comparison is case-insensitive, so match stored values the same way.
const canon = (values) => {
  const m = new Map(Object.values(values).map((v) => [v.toLowerCase(), v]));
  return (v) => (v == null ? "" : m.get(String(v).trim().toLowerCase()) ?? String(v).trim());
};
export const canonStatus = canon(S);
export const canonGateStatus = canon(G);
export const str = (v) => (v == null ? "" : String(v).trim());

const STATUS_TONE = {
  [S.READY]: "ready",
  [S.REQUESTED_TRANSFER]: "enroute",
  [S.DRIVING_TO]: "enroute",
  [S.PLACED]: "occupied",
  [S.BEING_EMPTIED]: "emptying",
  [S.PAUSED]: "paused",
  [S.EMPTIED]: "pickup",
  [S.DRIVING_FROM]: "enroute",
};
export const statusTone = (s) => STATUS_TONE[s] || "neutral";

const GATE_TONE = {
  [G.EMPTY]: "free",
  [G.DRIVING_TO]: "enroute",
  [G.OCCUPIED]: "occupied",
  [G.BEING_EMPTIED]: "emptying",
  [G.READY_PICKUP]: "pickup",
  [G.BLOCKED]: "blocked",
};
export const gateTone = (gs) => GATE_TONE[gs] || "neutral";

const GATE_LABEL = {
  [G.EMPTY]: "Free",
  [G.DRIVING_TO]: "Truck en route",
  [G.OCCUPIED]: "Occupied",
  [G.BEING_EMPTIED]: "Being emptied",
  [G.READY_PICKUP]: "Ready for pickup",
  [G.BLOCKED]: "Blocked",
};
export const gateLabel = (gs) => GATE_LABEL[gs] || gs || "Unknown";

// What a gate's status should be, given the containers we know about.
export function expectedGateState(title, containers) {
  const here = containers.filter((c) => c.gate === title);
  const find = (...st) => here.find((c) => st.includes(c.status));
  let c;
  if ((c = find(S.BEING_EMPTIED, S.PAUSED))) return { gate_status: G.BEING_EMPTIED, container: c.container_number };
  if ((c = find(S.EMPTIED))) return { gate_status: G.READY_PICKUP, container: c.container_number };
  if ((c = find(S.PLACED, S.REQUESTED_TRANSFER))) return { gate_status: G.OCCUPIED, container: c.container_number };
  if ((c = find(S.DRIVING_TO))) return { gate_status: G.DRIVING_TO, container: c.container_number };
  return { gate_status: G.EMPTY, container: "" };
}

export function gateSortKey(title) {
  if (!title) return null;
  const n = parseFloat(title);
  return isNaN(n) ? 1e9 : n;
}
export const byGateTitle = (a, b) =>
  (gateSortKey(a) ?? 0) - (gateSortKey(b) ?? 0) || String(a).localeCompare(String(b));

// When the container entered its current status.
export function statusSince(c) {
  switch (c.status) {
    case S.READY: return c.dropped_by_forwarder;
    case S.REQUESTED_TRANSFER: return c.requested_transfer;
    case S.DRIVING_TO: return c.driving_to_gate;
    case S.PLACED: return c.placed_at_gate;
    case S.BEING_EMPTIED: return c.emptying_resumed || c.started_emptying;
    case S.PAUSED: return c.emptying_paused;
    case S.EMPTIED: return c.finished_emptying;
    case S.DRIVING_FROM: return c.picked_from_gate;
    case S.RETURNED: return c.dropped_for_return;
    default: return null;
  }
}

// Hours spent emptying, excluding the (single) pause. null if emptying hasn't started.
export function emptyingHours(c, end = c.finished_emptying || Date.now()) {
  if (!c.started_emptying) return null;
  const endMs = new Date(end).getTime();
  let ms = endMs - Date.parse(c.started_emptying);
  if (c.emptying_paused) {
    const resumed = c.emptying_resumed ? Date.parse(c.emptying_resumed) : endMs;
    ms -= Math.max(0, resumed - Date.parse(c.emptying_paused));
  }
  return Math.max(0, Math.round(ms / 36e3) / 100);
}

const pad = (n) => String(n).padStart(2, "0");
const toDate = (v) => {
  if (!v) return null;
  const d = v instanceof Date ? v : new Date(v);
  return isNaN(d) ? null : d;
};
export function fmtDateTime(v) {
  const d = toDate(v);
  return d ? `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}` : "";
}
export function fmtShort(v) {
  const d = toDate(v);
  if (!d) return "";
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  return sameDay ? `Today ${pad(d.getHours())}:${pad(d.getMinutes())}` : `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
export function fmtTime(v) {
  const d = toDate(v);
  return d ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : "";
}
export function fmtDuration(ms) {
  const m = Math.floor(ms / 60000);
  if (m < 1) return "under a minute";
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} h ${m % 60} min`;
  return `${Math.floor(h / 24)} d ${h % 24} h`;
}
export function fmtAgo(v, now = Date.now()) {
  const d = toDate(v);
  if (!d) return "";
  const ms = now - d.getTime();
  return ms < 60000 ? "just now" : `${fmtDuration(ms)} ago`;
}
export const fmtHours = (h) => fmtDuration(h * 3.6e6);

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);

// ISO 6346: 4 letters + 7 digits, e.g. MSKU1234567.
export const looksLikeContainerNo = (s) => /^[A-Z]{4}\d{7}$/.test(s);

export const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};

// Shrink a camera photo to a sensible email attachment.
export async function compressImage(file, maxSide = 1600, quality = 0.8) {
  const bmp = await createImageBitmap(file);
  const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bmp.width * scale);
  canvas.height = Math.round(bmp.height * scale);
  canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((res, rej) =>
    canvas.toBlob((b) => (b ? res(b) : rej(new Error("could not encode the photo"))), "image/jpeg", quality));
  const url = await new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result);
    r.onerror = () => rej(r.error);
    r.readAsDataURL(blob);
  });
  return { url, base64: url.split(",")[1], size: blob.size };
}
