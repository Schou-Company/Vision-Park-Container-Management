// Every status change. The server does the real work in one transaction (status check, container,
// gate, history, emails) - see app/services/workflow.py. Email problems come back as warnings.
import { api } from "./api.js";
import { refresh } from "./store.js";

const act = async (path, body) => {
  try {
    return await api(path, { method: "POST", body: body ?? {} });
  } finally {
    refresh();
  }
};
const c_ = (c, action, body) => act(`/api/containers/${encodeURIComponent(c.id)}/${action}`, body);
const g_ = (g, action, body) => act(`/api/gates/${encodeURIComponent(g.id)}/${action}`, body);

// ---------- Driver ----------
export const driveToGate = (c, gate) => c_(c, "drive-to-gate", { gate });
export const placedAtGate = (c, gate) => c_(c, "placed-at-gate", { gate });
export const pickedFromGate = (c) => c_(c, "picked-from-gate");
export const droppedForReturn = (c) => c_(c, "dropped-for-return");
export const sendNotFullyLoadedPhoto = (c, photo) => c_(c, "not-fully-loaded-photo", { base64: photo.base64 });

// ---------- Gate ----------
export const startEmptying = (c) => c_(c, "start-emptying");
export const pauseEmptying = (c) => c_(c, "pause-emptying");
export const resumeEmptying = (c) => c_(c, "resume-emptying");
export const finishEmptying = (c, { people, loadingType, method }) =>
  c_(c, "finish-emptying", { people: Number(people), loadingType, method });

// ---------- Management ----------
export const requestTransfer = (c, gate) => c_(c, "request-transfer", { gate });
export const setRequestedGate = (c, gate) => c_(c, "requested-gate", { gate: gate || null });
export const addContainer = ({ number, po, date, notes, forwarder }) =>
  act("/api/containers", { number, po, date, notes, forwarder });
export const blockGate = (g, reason) => g_(g, "block", { reason });
export const unblockGate = (g) => g_(g, "unblock");
export const fixGate = (g) => g_(g, "fix");

export const editContainer = async (c, changes) => {
  try {
    return await api(`/api/containers/${encodeURIComponent(c.id)}`, { method: "PATCH", body: changes });
  } finally {
    refresh();
  }
};

// ---------- Intake review ----------
export const resolveDocument = (id, orders) => act(`/api/intake/documents/${id}/resolve`, { orders });
export const dismissDocument = (id) => act(`/api/intake/documents/${id}/dismiss`);
