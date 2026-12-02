// Management: correct a container's data (replaces editing the SharePoint list by hand) + search the full history.
import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { CONFIG } from "../config.js";
import { api } from "../api.js";
import { fmtDateTime, fmtShort, looksLikeContainerNo } from "../model.js";
import { Modal, ActionButton, StatusChip } from "../ui.js";
import * as A from "../actions.js";

const TS = [
  ["dropped_by_forwarder", "Dropped by forwarder"],
  ["requested_transfer", "Transfer requested"],
  ["driving_to_gate", "Driving to gate"],
  ["placed_at_gate", "Placed at gate"],
  ["started_emptying", "Started emptying"],
  ["emptying_paused", "Paused"],
  ["emptying_resumed", "Resumed"],
  ["finished_emptying", "Finished emptying"],
  ["picked_from_gate", "Picked from gate"],
  ["dropped_for_return", "Dropped for return"],
];

const pad = (n) => String(n).padStart(2, "0");
// ISO (UTC) <-> value of <input type="datetime-local"> (local time)
const toLocalInput = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const fromLocalInput = (v) => (v ? new Date(v).toISOString().replace(/\.\d{3}Z$/, "Z") : null);

export function EditContainerModal({ c, onClose }) {
  const initial = {
    Title: c.Title, container_number: c.container_number, forwarder: c.forwarder || "", incoming_notes: c.incoming_notes || "",
    number_of_people: c.number_of_people ?? "", loading_type: c.loading_type || "", emptying_method: c.emptying_method || "",
    ...Object.fromEntries(TS.map(([k]) => [k, toLocalInput(c[k])])),
  };
  const [f, setF] = useState(initial);
  const [history, setHistory] = useState(null);
  useEffect(() => { api(`/api/containers/${c.id}/events`).then(setHistory).catch(() => setHistory([])); }, [c.id]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const changes = {};
  for (const k of Object.keys(f)) {
    if (f[k] === initial[k]) continue;
    changes[k] = TS.some(([t]) => t === k) ? fromLocalInput(f[k]) : f[k] === "" ? null : f[k];
  }
  const number = String(f.container_number).toUpperCase().replace(/\s+/g, "");
  const valid = f.Title.trim() && number;
  const options = (list, cur) => [...new Set([cur, ...list])].filter((x) => x !== undefined).map((x) => html`<option value=${x}>${x || "—"}</option>`);

  return html`<${Modal} title=${"Edit " + c.container_number} onClose=${onClose} wide>
    <form class="form" onSubmit=${(e) => e.preventDefault()}>
      <p class="muted small">Status: <${StatusChip} status=${c.status} /> ${c.gate ? `· gate ${c.gate}` : ""} — status and gate change through the normal actions. Every correction is recorded in the history.</p>
      <div class="form-grid">
        <label>PO number<input value=${f.Title} onInput=${set("Title")} /></label>
        <label>Container number<input value=${f.container_number} onInput=${set("container_number")} /></label>
        ${number && !looksLikeContainerNo(number) ? html`<p class="hint">Container numbers are usually 4 letters + 7 digits.</p>` : null}
        <label>Forwarder<select value=${f.forwarder} onChange=${set("forwarder")}>${options(["", ...CONFIG.forwarders], f.forwarder)}</select></label>
        <label>Notes<input list="edit-notes" value=${f.incoming_notes} onInput=${set("incoming_notes")} />
          <datalist id="edit-notes">${CONFIG.notesSuggestions.map((x) => html`<option value=${x} />`)}</datalist></label>
        <label>Number of people<input type="number" min="1" max=${CONFIG.maxPeople} value=${f.number_of_people} onInput=${set("number_of_people")} /></label>
        <label>Loading type<select value=${f.loading_type} onChange=${set("loading_type")}>${options(["", ...CONFIG.loadingTypes], f.loading_type)}</select></label>
        <label>Emptying method<select value=${f.emptying_method} onChange=${set("emptying_method")}>${options(["", ...CONFIG.emptyingMethods], f.emptying_method)}</select></label>
      </div>
      <h4>Times (local)</h4>
      <div class="form-grid">
        ${TS.map(([k, label]) => html`<label key=${k}>${label}<input type="datetime-local" value=${f[k]} onInput=${set(k)} /></label>`)}
      </div>
      <div class="form-actions">
        <button type="button" class="btn ghost" onClick=${onClose}>Cancel</button>
        <${ActionButton} disabled=${!valid || !Object.keys(changes).length} onClick=${() => A.editContainer(c, changes)}
          success=${`${c.container_number} updated`} onDone=${onClose}>Save changes<//>
      </div>
    </form>
    <h4>History</h4>
    ${history == null ? html`<p class="muted">Loading…</p>` : !history.length ? html`<p class="muted small">No recorded actions (imported from SharePoint).</p>`
      : html`<ul class="small history">${history.map((e, i) => html`<li key=${i}>${fmtDateTime(e.at)} · <b>${e.action}</b>
          ${e.to && e.from !== e.to ? ` → ${e.to}` : ""} · ${e.actorName ? `${e.actorName} (${e.actor})` : e.actor}
          ${e.details?.changes ? html`<span class="muted"> — ${Object.entries(e.details.changes).map(([k, [a, b]]) => `${k}: ${a ?? "—"} → ${b ?? "—"}`).join("; ")}</span>` : null}</li>`)}</ul>`}
  <//>`;
}

export function SearchModal({ onClose, onEdit }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState(null);
  const search = () => api(`/api/containers?q=${encodeURIComponent(q.trim())}&limit=200`).then(setRows);
  return html`<${Modal} title="Search all containers" onClose=${onClose} wide>
    <form class="toolbar" onSubmit=${(e) => { e.preventDefault(); search(); }}>
      <input type="search" placeholder="Container or PO (part is enough)" value=${q} onInput=${(e) => setQ(e.target.value)} autofocus />
      <button type="submit" class="btn sm">Search</button>
      <span class="muted small push">Includes returned containers. Newest first.</span>
    </form>
    ${rows == null ? null : !rows.length ? html`<p class="empty">Nothing found.</p>` : html`<div class="tbl-wrap"><table class="tbl compact">
      <thead><tr><th>PO</th><th>Container</th><th>Status</th><th>Arrived</th><th>Emptied</th><th>Notes</th><th></th></tr></thead>
      <tbody>${rows.map((c) => html`<tr key=${c.id}>
        <td>${c.Title}</td><td class="mono">${c.container_number}</td><td><${StatusChip} status=${c.status} /></td>
        <td class="nowrap">${fmtShort(c.dropped_by_forwarder)}</td><td class="nowrap">${fmtShort(c.finished_emptying)}</td>
        <td class="notes">${c.incoming_notes}</td>
        <td><button type="button" class="btn sm ghost" onClick=${() => onEdit(c)}>Edit</button></td>
      </tr>`)}</tbody>
    </table></div>`}
  <//>`;
}
