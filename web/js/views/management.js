// Management view – PC. Overview table, filters, transfers, manual add, block/unblock gates.
import { html, useState, useMemo } from "../../vendor/preact-htm.js";
import { CONFIG } from "../config.js";
import { useStore } from "../store.js";
import {
  S, SID, G, AT_GATE_STATUSES, gateSortKey, gateTone, gateLabel, fmtShort, expectedGateState,
  looksLikeContainerNo, todayIso, statusTone,
} from "../model.js";
import { TopBar, LoadError, StatusChip, Kpis, ActionButton, Modal, perform } from "../ui.js";
import { openFile } from "../api.js";
import { FinishForm } from "./gate.js";
import { EditContainerModal, SearchModal } from "./edit.js";
import * as A from "../actions.js";

const COLS = [
  { key: "Title", label: "PO" },
  { key: "container_number", label: "Container" },
  { key: "status", label: "Status", val: (r) => Number(SID[r.status] ?? 99) },
  { key: "requested_gate", label: "Req. gate", val: (r) => gateSortKey(r.requested_gate) },
  { key: "gate", label: "Gate", val: (r) => gateSortKey(r.gate) },
  { key: "area", label: "Area" },
  { key: "dropped_by_forwarder", label: "Arrived", date: true },
  { key: "started_emptying", label: "Started", date: true },
  { key: "finished_emptying", label: "Finished", date: true },
  { key: "incoming_notes", label: "Notes" },
];

function sortRows(rows, { key, dir }) {
  const col = COLS.find((c) => c.key === key);
  const val = col.val || (col.date ? (r) => (r[key] ? Date.parse(r[key]) : null) : (r) => String(r[key] ?? "").toLowerCase() || null);
  return [...rows].sort((a, b) => {
    const x = val(a), y = val(b);
    if (x == null || y == null) return x == null && y == null ? 0 : x == null ? 1 : -1; // blanks last
    return (x < y ? -1 : x > y ? 1 : 0) * dir;
  });
}

export function Management() {
  const s = useStore();
  const [q, setQ] = useState("");
  const [notesQ, setNotesQ] = useState("");
  const [area, setArea] = useState("");
  const [statusF, setStatusF] = useState("");
  const [sort, setSort] = useState({ key: "dropped_by_forwarder", dir: 1 });
  const [modal, setModal] = useState(null);
  const close = () => setModal(null);

  const areaOf = useMemo(() => new Map(s.gates.map((g) => [g.Title, g.area])), [s.gates]);
  const areas = useMemo(() => [...new Set(s.gates.map((g) => g.area).filter(Boolean))].sort(), [s.gates]);
  const n = q.trim().toLowerCase(), nn = notesQ.trim().toLowerCase();
  const rows = sortRows(
    s.containers
      .map((c) => ({ ...c, area: areaOf.get(c.gate) || "" }))
      .filter((c) =>
        (!n || c.container_number.toLowerCase().includes(n) || c.Title.toLowerCase().includes(n)) &&
        (!nn || String(c.incoming_notes || "").toLowerCase().includes(nn)) &&
        (!area || c.area === area) &&
        (!statusF || c.status === statusF)),
    sort);
  const cnt = (...st) => s.containers.filter((c) => st.includes(c.status)).length;
  const gateCnt = (st) => s.gates.filter((g) => g.gate_status === st).length;
  const filtered = n || nn || area || statusF;

  return html`<${TopBar} title="Management">
      <button type="button" class="btn sm" onClick=${() => setModal({ type: "add" })}>+ Add container</button>
      <button type="button" class="btn sm ghost" onClick=${() => setModal({ type: "search" })}>Search all…</button>
      <button type="button" class="btn sm ghost" onClick=${() => setModal({ type: "gates" })}>Gates…</button>
    <//>
    <main class="page wide">
      <${LoadError} />
      <${Kpis} items=${[
        { label: "On premises", value: s.containers.length },
        { label: "Ready", value: cnt(S.READY), tone: "ready" },
        { label: "At gate", value: cnt(...AT_GATE_STATUSES), tone: "occupied" },
        { label: "Being emptied", value: cnt(S.BEING_EMPTIED, S.PAUSED), tone: "emptying" },
        { label: "Free gates", value: gateCnt(G.EMPTY), tone: "free" },
        { label: "Blocked gates", value: gateCnt(G.BLOCKED), tone: "blocked" },
      ]} />
      <div class="toolbar">
        <input type="search" placeholder="Container or PO" aria-label="Filter by container or PO" value=${q} onInput=${(e) => setQ(e.target.value)} />
        <input type="search" placeholder="Notes" aria-label="Filter by notes" value=${notesQ} onInput=${(e) => setNotesQ(e.target.value)} />
        <select aria-label="Filter by area" value=${area} onChange=${(e) => setArea(e.target.value)}>
          <option value="">All areas</option>
          ${areas.map((a) => html`<option value=${a}>${a}</option>`)}
        </select>
        <select aria-label="Filter by status" value=${statusF} onChange=${(e) => setStatusF(e.target.value)}>
          <option value="">All statuses</option>
          ${Object.values(S).filter((x) => x !== S.RETURNED).map((x) => html`<option value=${x}>${x}</option>`)}
        </select>
        ${filtered ? html`<button type="button" class="btn sm ghost" onClick=${() => { setQ(""); setNotesQ(""); setArea(""); setStatusF(""); }}>Clear filters</button>` : null}
        <span class="muted small push">${rows.length} of ${s.containers.length} containers</span>
      </div>
      <div class="tbl-wrap">
        <table class="tbl">
          <thead><tr>
            ${COLS.map((col) => {
              const active = sort.key === col.key;
              return html`<th key=${col.key} aria-sort=${active ? (sort.dir > 0 ? "ascending" : "descending") : "none"}>
                <button type="button" class="th-sort" onClick=${() => setSort((p) => ({ key: col.key, dir: p.key === col.key ? -p.dir : 1 }))}>
                  ${col.label}<span class="arrow" aria-hidden="true">${active ? (sort.dir > 0 ? "▲" : "▼") : ""}</span>
                </button>
              </th>`;
            })}
            <th><span class="sr-only">Actions</span></th>
          </tr></thead>
          <tbody>
            ${rows.map((c) => html`<tr key=${c.id} class=${"trow t-" + statusTone(c.status)}>
              <td>${c.Title}</td>
              <td class="mono strong">${c.container_number}</td>
              <td><${StatusChip} status=${c.status} /></td>
              <td>${c.status === S.READY ? html`<${RequestedGateSelect} c=${c} gates=${s.gates} />` : c.requested_gate}</td>
              <td class="strong">${c.gate}</td>
              <td>${c.area}</td>
              <td class="nowrap">${fmtShort(c.dropped_by_forwarder)}</td>
              <td class="nowrap">${fmtShort(c.started_emptying)}</td>
              <td class="nowrap">${fmtShort(c.finished_emptying)}</td>
              <td class="notes">${c.incoming_notes}</td>
              <td class="row-actions"><${RowActions} c=${c} open=${setModal} />
                <button type="button" class="btn sm ghost" title="Correct data" onClick=${() => setModal({ type: "edit", c })}>Edit</button></td>
            </tr>`)}
          </tbody>
        </table>
        ${s.loaded && !rows.length ? html`<p class="empty">No containers match.</p>` : null}
        ${!s.loaded ? html`<p class="muted">Loading…</p>` : null}
      </div>
      <p class="muted small links">
        <a href="#/review">Intake & review${s.needsReview ? ` (${s.needsReview} waiting)` : ""}</a> ·
        <button type="button" class="linkish" onClick=${() => perform(() => openFile("/api/export/containers.csv", "containers.csv"))}>Export all containers (CSV)</button> ·
        <a href="#/system">System</a>
      </p>
    </main>
    ${modal?.type === "add" ? html`<${AddContainerModal} onClose=${close} />` : null}
    ${modal?.type === "gates" ? html`<${GatesModal} onClose=${close} />` : null}
    ${modal?.type === "edit" ? html`<${EditContainerModal} c=${modal.c} onClose=${close} />` : null}
    ${modal?.type === "search" ? html`<${SearchModal} onEdit=${(c) => setModal({ type: "edit", c })} onClose=${close} />` : null}
    ${modal?.type === "transfer" ? html`<${TransferModal} c=${modal.c} onClose=${close} />` : null}
    ${modal?.type === "finish" ? html`<${Modal} title=${"Finish emptying – " + modal.c.container_number} onClose=${close}>
        <${FinishForm} c=${modal.c} onDone=${close} />
      <//>` : null}`;
}

function RequestedGateSelect({ c, gates }) {
  const change = (e) => {
    const v = e.target.value;
    perform(() => A.setRequestedGate(c, v), v ? `${c.container_number}: requested gate ${v}` : `${c.container_number}: requested gate cleared`);
  };
  return html`<select class="sm" aria-label=${"Requested gate for " + c.container_number} value=${c.requested_gate} onChange=${change}>
    <option value="">—</option>
    ${gates.map((g) => html`<option value=${g.Title}>${g.Title}${g.gate_status !== G.EMPTY ? ` (${gateLabel(g.gate_status).toLowerCase()})` : ""}</option>`)}
  </select>`;
}

function RowActions({ c, open }) {
  const transfer = html`<button type="button" class="btn sm ghost" onClick=${() => open({ type: "transfer", c })}>Transfer…</button>`;
  switch (c.status) {
    case S.PLACED:
      return html`<${ActionButton} size="sm" onClick=${() => A.startEmptying(c)} success=${`Started emptying ${c.container_number}`}>Start emptying<//>${transfer}`;
    case S.BEING_EMPTIED:
      return html`<button type="button" class="btn sm success" onClick=${() => open({ type: "finish", c })}>Finish…</button>
        ${!c.emptying_paused ? html`<${ActionButton} size="sm" tone="ghost" title="Only once per container – for overnight, weekends etc."
          onClick=${() => A.pauseEmptying(c)} success=${`Paused ${c.container_number}`}>Pause<//>` : null}`;
    case S.PAUSED:
      return html`<${ActionButton} size="sm" onClick=${() => A.resumeEmptying(c)} success=${`Resumed ${c.container_number}`}>Resume<//>`;
    case S.REQUESTED_TRANSFER:
      return transfer;
    default:
      return null;
  }
}

function AddContainerModal({ onClose }) {
  const s = useStore();
  const [f, setF] = useState({ number: "", po: CONFIG.defaultPoPrefix, forwarder: CONFIG.defaultForwarder, date: todayIso(), notes: "" });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const number = f.number.toUpperCase().replace(/\s+/g, "");
  const dup = number && s.containers.some((c) => c.container_number.toUpperCase() === number);
  const valid = number && f.po.trim() && f.date;
  return html`<${Modal} title="Add container manually" onClose=${onClose}>
    <form class="form" onSubmit=${(e) => e.preventDefault()}>
      <label>Container number
        <input value=${f.number} onInput=${set("number")} placeholder="e.g. MSKU1234567" autocomplete="off" />
      </label>
      ${dup ? html`<p class="warn-line">${number} is already on the premises.</p>` : null}
      ${number && !looksLikeContainerNo(number) ? html`<p class="hint">Container numbers are usually 4 letters + 7 digits.</p>` : null}
      <label>PO number<input value=${f.po} onInput=${set("po")} autocomplete="off" /></label>
      <label>Forwarder
        <select value=${f.forwarder} onChange=${set("forwarder")}>${CONFIG.forwarders.map((x) => html`<option value=${x}>${x}</option>`)}</select>
      </label>
      <label>Arrived on premises<input type="date" value=${f.date} onInput=${set("date")} /></label>
      <label>Notes
        <input list="notes-suggestions" value=${f.notes} onInput=${set("notes")} autocomplete="off" />
        <datalist id="notes-suggestions">${CONFIG.notesSuggestions.map((x) => html`<option value=${x} />`)}</datalist>
      </label>
      <div class="form-actions">
        <button type="button" class="btn ghost" onClick=${onClose}>Cancel</button>
        <${ActionButton} disabled=${!valid} onClick=${() => A.addContainer({ ...f, number })} success=${`Container ${number} added`} onDone=${onClose}>Add container<//>
      </div>
    </form>
  <//>`;
}

function TransferModal({ c, onClose }) {
  const s = useStore();
  const [to, setTo] = useState(c.status === S.REQUESTED_TRANSFER ? c.requested_gate : "");
  return html`<${Modal} title=${"Transfer " + c.container_number} onClose=${onClose}>
    <form class="form" onSubmit=${(e) => e.preventDefault()}>
      <p>Currently at gate <b>${c.gate || "—"}</b>. A driver will see the request in the Driver view.</p>
      <label>Move to gate
        <select value=${to} onChange=${(e) => setTo(e.target.value)}>
          <option value="">Choose a gate</option>
          ${s.gates.filter((g) => g.Title !== c.gate).map((g) => html`<option value=${g.Title}>${g.Title} – ${gateLabel(g.gate_status).toLowerCase()}</option>`)}
        </select>
      </label>
      <div class="form-actions">
        <button type="button" class="btn ghost" onClick=${onClose}>Cancel</button>
        <${ActionButton} disabled=${!to} onClick=${() => A.requestTransfer(c, to)} success=${`Transfer of ${c.container_number} to gate ${to} requested`} onDone=${onClose}>Request transfer<//>
      </div>
    </form>
  <//>`;
}

function GatesModal({ onClose }) {
  const s = useStore();
  const [reasons, setReasons] = useState({});
  return html`<${Modal} wide title="Gates" onClose=${onClose}>
    <div class="tbl-wrap">
      <table class="tbl">
        <thead><tr><th>Gate</th><th>Area</th><th>Status</th><th>Container</th><th>Comment</th><th>Block reason</th><th><span class="sr-only">Actions</span></th></tr></thead>
        <tbody>
          ${s.gates.map((g) => {
            const blocked = g.gate_status === G.BLOCKED;
            const exp = expectedGateState(g.Title, s.containers);
            const outOfSync = !blocked && (exp.gate_status !== g.gate_status || exp.container !== g.container);
            return html`<tr key=${g.id}>
              <td class="strong">${g.Title}</td>
              <td>${g.area}</td>
              <td><span class=${"chip t-" + gateTone(g.gate_status)}>${gateLabel(g.gate_status)}</span>
                ${outOfSync ? html`<div class="warn-line small" title="Based on the containers in the list">Should be: ${gateLabel(exp.gate_status).toLowerCase()}${exp.container ? " · " + exp.container : ""}</div>` : null}
              </td>
              <td class="mono">${g.container}</td>
              <td>${g.comment}</td>
              <td>${blocked ? null : html`<input class="sm" placeholder="Reason" aria-label=${"Block reason for gate " + g.Title}
                value=${reasons[g.id] || ""} onInput=${(e) => setReasons({ ...reasons, [g.id]: e.target.value })} />`}</td>
              <td class="row-actions">
                ${blocked
                  ? html`<${ActionButton} size="sm" tone="ghost" onClick=${() => A.unblockGate(g)} success=${`Gate ${g.Title} unblocked`}>Unblock<//>`
                  : html`<${ActionButton} size="sm" tone="danger" disabled=${!(reasons[g.id] || "").trim()} title="Enter a reason first"
                      onClick=${() => A.blockGate(g, reasons[g.id].trim())} success=${`Gate ${g.Title} blocked`}>Block<//>`}
                ${outOfSync ? html`<${ActionButton} size="sm" tone="ghost" onClick=${() => A.fixGate(g)} success=${`Gate ${g.Title} corrected`}>Fix<//>` : null}
              </td>
            </tr>`;
          })}
        </tbody>
      </table>
    </div>
  <//>`;
}
