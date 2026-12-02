// Live copy of the active containers and all gates. The server pushes a tiny event on every change
// (Server-Sent Events read with fetch, so the sign-in token can be sent); we then re-fetch /api/state.
// If the live connection drops we fall back to polling.
import { useState, useEffect } from "../vendor/preact-htm.js";
import { CONFIG, loadConfig } from "./config.js";
import { api } from "./api.js";
import { S, canonStatus, canonGateStatus, str } from "./model.js";

export const state = {
  containers: [], // every container not yet "Dropped for empty return"
  gates: [],
  needsReview: 0, // intake documents waiting for manual review
  loaded: false,
  syncing: false,
  error: null,
  lastSync: null,
  live: false, // true while the server event stream is connected
};

const listeners = new Set();
export const emit = () => listeners.forEach((f) => f());

export function useStore() {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    listeners.add(f);
    return () => listeners.delete(f);
  }, []);
  return state;
}

export const normContainer = (c) => ({
  ...c,
  status: canonStatus(c.status),
  container_number: str(c.container_number),
  Title: str(c.Title),
  gate: str(c.gate),
  requested_gate: str(c.requested_gate),
});

const normGate = (g) => ({
  ...g,
  Title: str(g.Title),
  gate_status: canonGateStatus(g.gate_status),
  container: str(g.container),
  area: str(g.area),
  comment: str(g.comment),
});

let inflight = null;
let again = false;
export function refresh() {
  if (inflight) {
    again = true; // a change arrived while loading - load once more afterwards
    return inflight;
  }
  state.syncing = true;
  emit();
  inflight = (async () => {
    try {
      const r = await api("/api/state");
      state.containers = r.containers.map(normContainer).filter((c) => c.status !== S.RETURNED);
      state.gates = r.gates.map(normGate);
      state.needsReview = r.needsReview || 0;
      state.error = null;
      state.lastSync = new Date();
      state.loaded = true;
    } catch (e) {
      console.error(e);
      state.error = e.message || String(e);
    } finally {
      state.syncing = false;
      inflight = null;
      emit();
      if (again) {
        again = false;
        refresh();
      }
    }
  })();
  return inflight;
}

// ---------- polling fallback ----------
let timer = null;
let interval = null; // null = default
const currentInterval = () => interval ?? (state.live ? CONFIG.pollSeconds : CONFIG.offlinePollSeconds);
function schedule() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    if (!document.hidden) await refresh();
    schedule();
  }, currentInterval() * 1000);
}
export function setPollInterval(seconds) {
  interval = seconds;
  schedule();
}
export const resetPollInterval = () => setPollInterval(null);

// ---------- live events ----------
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function listen() {
  for (;;) {
    try {
      const res = await api("/api/events", { raw: true });
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      state.live = true;
      emit();
      refresh(); // catch up on anything missed while disconnected
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, i);
          buf = buf.slice(i + 2);
          const data = chunk.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5)).join("\n");
          if (!data) continue;
          let msg = {};
          try { msg = JSON.parse(data); } catch {}
          if (msg.kind === "config") loadConfig(api).then(emit).catch(console.error);
          else refresh();
        }
      }
    } catch (e) {
      console.warn("live updates disconnected", e);
    }
    state.live = false;
    emit();
    schedule();
    await sleep(5000);
  }
}

export function startLive() {
  refresh();
  schedule();
  listen();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });
  addEventListener("online", () => refresh());
}
