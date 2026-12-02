// Admin - staff names, gates and business settings (recipients, choices, kiosk layout).
import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { api } from "../api.js";
import { refresh } from "../store.js";
import { TopBar, ActionButton } from "../ui.js";

export function Admin() {
  return html`<${TopBar} title="Admin" />
    <main class="page narrow">
      <${StaffAdmin} />
      <${GateAdmin} />
      <${SettingsAdmin} />
    </main>`;
}

function StaffAdmin() {
  const [rows, setRows] = useState([]);
  const [name, setName] = useState("");
  const load = () => api("/api/staff?all=true").then(setRows);
  useEffect(() => { load(); }, []);
  return html`<section class="panel">
    <h3>Staff names</h3>
    <p class="muted small">Shown in the "Working:" picker on shared tablets.</p>
    <ul class="plain">${rows.map((s) => html`<li key=${s.id}>
      <span class=${s.active ? "" : "muted"}>${s.name}${s.active ? "" : " (hidden)"}</span>
      <${ActionButton} size="sm" tone="ghost" onClick=${() => api(`/api/staff/${s.id}`, { method: "PUT", body: { name: s.name, active: !s.active } })}
        onDone=${load}>${s.active ? "Hide" : "Show"}<//>
    </li>`)}</ul>
    <div class="row-actions">
      <input placeholder="Name" value=${name} onInput=${(e) => setName(e.target.value)} />
      <${ActionButton} size="sm" disabled=${!name.trim()} onClick=${() => api("/api/staff", { method: "POST", body: { name: name.trim() } })}
        success="Added" onDone=${() => { setName(""); load(); }}>Add<//>
    </div>
  </section>`;
}

function GateAdmin() {
  const [rows, setRows] = useState([]);
  const [f, setF] = useState({ title: "", area: "" });
  const load = () => api("/api/gates/all").then(setRows);
  useEffect(() => { load(); }, []);
  const save = (g, changes) => api(`/api/gates/${g.id}`, { method: "PUT", body: { title: g.Title, area: g.area, active: g.active, ...changes } })
    .then(() => { load(); refresh(); });
  return html`<section class="panel">
    <h3>Gates</h3>
    <div class="tbl-wrap"><table class="tbl compact">
      <thead><tr><th>Gate</th><th>Area</th><th>Status</th><th>In use</th></tr></thead>
      <tbody>${rows.map((g) => html`<tr key=${g.id}>
        <td>${g.Title}</td>
        <td><input value=${g.area} size="10" onChange=${(e) => save(g, { area: e.target.value })} /></td>
        <td>${g.gate_status}</td>
        <td><input type="checkbox" checked=${g.active} onChange=${(e) => save(g, { active: e.target.checked })} /></td>
      </tr>`)}</tbody>
    </table></div>
    <div class="row-actions">
      <input placeholder="Gate name, e.g. 41" value=${f.title} onInput=${(e) => setF({ ...f, title: e.target.value })} size="12" />
      <input placeholder="Area" value=${f.area} onInput=${(e) => setF({ ...f, area: e.target.value })} size="10" />
      <${ActionButton} size="sm" disabled=${!f.title.trim()} onClick=${() => api("/api/gates", { method: "POST", body: { title: f.title.trim(), area: f.area.trim(), active: true } })}
        success="Gate added" onDone=${() => { setF({ title: "", area: "" }); load(); refresh(); }}>Add gate<//>
    </div>
    <p class="muted small">Remember to place new gates on the kiosk board (setting "kioskColumns" below).</p>
  </section>`;
}

function SettingsAdmin() {
  const [data, setData] = useState(null);
  const [drafts, setDrafts] = useState({});
  useEffect(() => { api("/api/settings").then(setData); }, []);
  if (!data) return html`<section class="panel"><h3>Settings</h3><p class="muted">Loading…</p></section>`;
  return html`<section class="panel">
    <h3>Settings</h3>
    <p class="muted small">JSON values. Changes apply to every device immediately.</p>
    ${Object.keys(data.defaults).map((k) => {
      const text = drafts[k] ?? JSON.stringify(data.values[k], null, 2);
      let parsed, bad = false;
      try { parsed = JSON.parse(text); } catch { bad = true; }
      return html`<div key=${k} class="setting">
        <label class="mono small"><b>${k}</b></label>
        <textarea rows=${Math.min(14, text.split("\n").length + 1)} class=${"mono small" + (bad ? " invalid" : "")}
          onInput=${(e) => setDrafts({ ...drafts, [k]: e.target.value })}>${text}</textarea>
        <div class="row-actions">
          <${ActionButton} size="sm" tone="ghost" onClick=${() => setDrafts({ ...drafts, [k]: JSON.stringify(data.defaults[k], null, 2) })}>Reset to default<//>
          <${ActionButton} size="sm" disabled=${bad || drafts[k] == null} onClick=${() => api(`/api/settings/${k}`, { method: "PUT", body: parsed })
            .then(() => { setData({ ...data, values: { ...data.values, [k]: parsed } }); const d = { ...drafts }; delete d[k]; setDrafts(d); })}
            success=${`${k} saved`}>Save<//>
        </div>
      </div>`;
    })}
  </section>`;
}
