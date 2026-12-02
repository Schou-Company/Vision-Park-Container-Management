// Intake: forwarder receipts the parsers couldn't read with certainty, recent documents, mail log, manual upload.
import { html, useState, useEffect, useCallback } from "../../vendor/preact-htm.js";
import { CONFIG } from "../config.js";
import { api, openFile } from "../api.js";
import { useStore, refresh } from "../store.js";
import { fmtDateTime, looksLikeContainerNo } from "../model.js";
import { TopBar, ActionButton, perform, toast } from "../ui.js";
import * as A from "../actions.js";

const TABS = [
  ["needs_review", "Needs review"],
  ["recent", "Recent documents"],
  ["mail", "Mail log"],
];

export function Review() {
  const s = useStore();
  const [tab, setTab] = useState("needs_review");
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState(null);

  const load = useCallback(() => {
    setErr(null);
    const path = tab === "mail" ? "/api/intake/messages" : `/api/intake/documents${tab === "needs_review" ? "?status=needs_review" : ""}`;
    api(path).then(setRows).catch((e) => setErr(e.message));
  }, [tab]);
  useEffect(() => { setRows(null); load(); }, [tab, s.needsReview]);

  const upload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    await perform(async () => {
      const d = await api("/api/intake/upload", { method: "POST", form });
      refresh();
      load();
      toast(`${d.file_name}: ${d.status.replace("_", " ")}`, d.status === "needs_review" ? "warn" : "ok");
    });
  };

  return html`<${TopBar} title="Intake" back="#/management" />
    <main class="page">
      <div class="toolbar">
        <div class="seg-tabs" role="tablist">
          ${TABS.map(([k, label]) => html`<button type="button" role="tab" aria-selected=${tab === k} class=${"btn sm " + (tab === k ? "primary" : "ghost")}
            onClick=${() => setTab(k)}>${label}${k === "needs_review" && s.needsReview ? ` (${s.needsReview})` : ""}</button>`)}
        </div>
        <label class="btn sm ghost">Upload a receipt PDF<input type="file" accept="application/pdf" hidden onChange=${upload} /></label>
      </div>
      <p class="muted small">Intake mode: <b>${CONFIG.intakeMode}</b>. Receipts are read automatically from the shared mailbox;
        only documents the parser can't read with certainty end up under "Needs review".</p>
      ${err ? html`<div class="banner error">${err}</div>` : null}
      ${rows == null ? html`<p class="muted">Loading…</p>`
        : tab === "mail" ? html`<${MailLog} rows=${rows} />`
        : !rows.length ? html`<p class="empty">${tab === "needs_review" ? "Nothing to review." : "No documents yet."}</p>`
        : tab === "needs_review" ? rows.map((d) => html`<${ReviewCard} key=${d.id} d=${d} onDone=${load} />`)
        : html`<${DocTable} rows=${rows} />`}
    </main>`;
}

const emptyOrder = () => ({ order_number: CONFIG.defaultPoPrefix || "PODK", container_number: "", note: "", forwarder: CONFIG.defaultForwarder || "", is_schou: true });

function ReviewCard({ d, onDone }) {
  const pre = (d.extracted?.orders || []).map((o) => ({
    order_number: o.order_number || "", container_number: o.container_number || "", note: o.note || "",
    forwarder: o.forwarder || "", is_schou: o.is_schou !== false,
  }));
  const [orders, setOrders] = useState(pre.length ? pre : [emptyOrder()]);
  const set = (i, k, v) => setOrders(orders.map((o, j) => (j === i ? { ...o, [k]: v } : o)));
  const norm = (o) => ({ ...o, order_number: o.order_number.trim().toUpperCase(), container_number: o.container_number.replace(/[\s-]/g, "").toUpperCase() });
  const valid = orders.length && orders.map(norm).every((o) => /^PODK\d{7}$/.test(o.order_number) && looksLikeContainerNo(o.container_number));
  return html`<article class="panel">
    <div class="gc-head">
      <div>
        <div class="cno">${d.file_name}</div>
        <div class="muted small">${d.subject || "uploaded"} · received ${fmtDateTime(d.received_at)} · parser ${d.parser || "–"}</div>
      </div>
      <button type="button" class="btn sm ghost" onClick=${() => perform(() => openFile(`/api/intake/documents/${d.id}/pdf`))}>Open PDF</button>
    </div>
    ${d.error ? html`<div class="banner warn">${d.error}</div>` : null}
    <div class="tbl-wrap"><table class="tbl compact">
      <thead><tr><th>PO</th><th>Container</th><th>Note</th><th>Forwarder</th><th>Delivered to Schou</th><th></th></tr></thead>
      <tbody>${orders.map((o, i) => html`<tr key=${i}>
        <td><input value=${o.order_number} onInput=${(e) => set(i, "order_number", e.target.value)} size="12" /></td>
        <td><input value=${o.container_number} onInput=${(e) => set(i, "container_number", e.target.value)} size="12" /></td>
        <td><input value=${o.note} onInput=${(e) => set(i, "note", e.target.value)} /></td>
        <td><select value=${o.forwarder} onChange=${(e) => set(i, "forwarder", e.target.value)}>
          ${[...new Set([o.forwarder, ...CONFIG.forwarders])].filter(Boolean).map((x) => html`<option value=${x}>${x}</option>`)}</select></td>
        <td><input type="checkbox" checked=${o.is_schou} onChange=${(e) => set(i, "is_schou", e.target.checked)} /></td>
        <td>${orders.length > 1 ? html`<button type="button" class="linkish" onClick=${() => setOrders(orders.filter((_, j) => j !== i))}>Remove</button>` : null}</td>
      </tr>`)}</tbody>
    </table></div>
    <div class="row-actions">
      <button type="button" class="btn sm ghost" onClick=${() => setOrders([...orders, emptyOrder()])}>Add a row</button>
      <span class="spacer"></span>
      <${ActionButton} tone="ghost" onClick=${() => A.dismissDocument(d.id)} success="Dismissed" onDone=${onDone}>Dismiss<//>
      <${ActionButton} disabled=${!valid} onClick=${() => A.resolveDocument(d.id, orders.map(norm))} success="Saved" onDone=${onDone}>
        ${valid ? "Confirm and create" : "PO = PODK + 7 digits, container = 4 letters + 7 digits"}
      <//>
    </div>
  </article>`;
}

function DocTable({ rows }) {
  return html`<div class="tbl-wrap"><table class="tbl compact">
    <thead><tr><th>Received</th><th>File</th><th>Parser</th><th>Result</th><th>Orders</th><th></th></tr></thead>
    <tbody>${rows.map((d) => html`<tr key=${d.id}>
      <td>${fmtDateTime(d.received_at)}</td>
      <td>${d.file_name}</td>
      <td>${d.parser}</td>
      <td>${d.status.replace("_", " ")}${d.error ? html`<div class="muted small">${d.error}</div>` : null}</td>
      <td class="mono small">${(d.extracted?.orders || []).map((o) => `${o.order_number} ${o.container_number}`).join(", ")}</td>
      <td><button type="button" class="linkish" onClick=${() => perform(() => openFile(`/api/intake/documents/${d.id}/pdf`))}>PDF</button></td>
    </tr>`)}</tbody>
  </table></div>`;
}

function MailLog({ rows }) {
  if (!rows.length) return html`<p class="empty">No mails processed yet.</p>`;
  return html`<div class="tbl-wrap"><table class="tbl compact">
    <thead><tr><th>Received</th><th>Subject</th><th>From</th><th>Mode</th><th>Status</th><th>Documents</th></tr></thead>
    <tbody>${rows.map((m) => html`<tr key=${m.id}>
      <td>${fmtDateTime(m.received_at)}</td>
      <td>${m.subject}</td>
      <td class="small">${m.sender}</td>
      <td>${m.mode}</td>
      <td>${m.status}${m.error ? html`<div class="err-text small">${m.error}</div>` : null}
        ${m.status === "error" ? html`<${ActionButton} size="sm" tone="ghost" onClick=${() => api(`/api/intake/messages/${m.id}/retry`, { method: "POST" })}
          success="Will be retried on the next run">Retry<//>` : null}</td>
      <td class="small">${m.documents.map((d) => `${d.file_name} (${d.status})`).join(", ")}</td>
    </tr>`)}</tbody>
  </table></div>`;
}
