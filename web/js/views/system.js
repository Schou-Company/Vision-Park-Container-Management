// System - server health, intake status, gate consistency, test email. Replaces the old SharePoint diagnostics.
import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { api } from "../api.js";
import { useStore } from "../store.js";
import { hasRole } from "../auth.js";
import { expectedGateState, G, gateLabel, fmtDateTime } from "../model.js";
import { TopBar, ActionButton } from "../ui.js";
import * as A from "../actions.js";

const Fact = ({ k, v }) => html`<div class="fact"><dt>${k}</dt><dd>${v ?? "–"}</dd></div>`;

export function System() {
  const s = useStore();
  const [h, setH] = useState(null);
  const [err, setErr] = useState(null);
  const load = () => api("/api/health").then(setH).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);

  const outOfSync = s.gates.filter((g) => {
    if (g.gate_status === G.BLOCKED) return false;
    const e = expectedGateState(g.Title, s.containers);
    return e.gate_status !== g.gate_status || e.container !== g.container;
  });
  const last = h?.intake?.last_result;

  return html`<${TopBar} title="System" />
    <main class="page narrow">
      ${err ? html`<div class="banner error">${err}</div>` : null}
      <section class="panel">
        <h3>Server</h3>
        <dl class="facts">
          <${Fact} k="Signed in as" v=${h ? `${h.user.username} (${h.user.roles.join(", ")})` : "…"} />
          <${Fact} k="Database" v=${h ? `${h.database.ok ? "OK" : "NOT REACHABLE"} · ${h.database.backend} · schema ${h.database.schema}` : "…"} />
          <${Fact} k="Live updates" v=${s.live ? "connected" : "not connected (polling)"} />
          <${Fact} k="Active containers" v=${s.containers.length} />
          <${Fact} k="Gates" v=${s.gates.length} />
          <${Fact} k="Email mode" v=${h && `${h.email.mode}${h.email.mode === "redirect" ? ` → ${h.email.redirectTo || "the acting user"}` : ""} · sender ${h.email.sender}`} />
          <${Fact} k="Keycloak" v=${h && (h.auth.disabled ? "DISABLED (development mode)" : `${h.auth.issuer} · client ${h.auth.clientId}`)} />
        </dl>
        ${hasRole("admin") ? html`<${ActionButton} tone="ghost" onClick=${async () => {
          const r = await api("/api/test-email", { method: "POST" });
          return { warnings: r.warning ? [r.warning] : [] };
        }} success="Test email sent">Send a test email<//>` : null}
      </section>

      <section class="panel">
        <h3>Mail intake</h3>
        <dl class="facts">
          <${Fact} k="Mode" v=${h?.intake.mode} />
          <${Fact} k="Mailbox" v=${h?.intake.mailbox} />
          <${Fact} k="Microsoft 365 connection" v=${h && (h.intake.graphConfigured ? "configured" : "NOT configured")} />
          <${Fact} k="LLM fallback" v=${h && (h.intake.llmConfigured ? "configured" : "off (unreadable receipts go to review)")} />
          <${Fact} k="Last run" v=${h?.intake.last_run ? fmtDateTime(h.intake.last_run) : "not yet"} />
          <${Fact} k="Last result" v=${last && `${last.messages} mails · ${last.documents} PDFs · ${last.created} created · ${last.duplicates} duplicates · ${last.external} customer drops · ${last.needs_review} to review`} />
          <${Fact} k="Waiting for review" v=${h?.intake.needsReview} />
        </dl>
        ${h?.intake.last_error ? html`<div class="banner error">${h.intake.last_error}</div>` : null}
        <p><a href="#/review">Open intake & review →</a></p>
        ${hasRole("admin") && h?.intake.mode !== "off" ? html`<${ActionButton} tone="ghost" onClick=${() => api("/api/intake/run", { method: "POST" }).then(load)}
          success="Intake run finished">Check the mailbox now<//>` : null}
      </section>

      <section class="panel">
        <h3>Gates whose status doesn't match the containers (${outOfSync.length})</h3>
        ${outOfSync.length
          ? html`<ul>${outOfSync.map((g) => {
              const e = expectedGateState(g.Title, s.containers);
              return html`<li key=${g.id}>Gate <b>${g.Title}</b>: "${gateLabel(g.gate_status)}" ${g.container ? `(${g.container})` : ""} → should be "${gateLabel(e.gate_status)}" ${e.container ? `(${e.container})` : ""}
                <${ActionButton} size="sm" tone="ghost" onClick=${() => A.fixGate(g)} success=${`Gate ${g.Title} corrected`}>Fix<//></li>`;
            })}</ul>`
          : html`<p class="muted">All good.</p>`}
      </section>

      ${h?.recentEmails?.length ? html`<section class="panel">
        <h3>Recent emails (since the server started)</h3>
        <ul class="small">${h.recentEmails.slice().reverse().map((m, i) => html`<li key=${i}><b>${m.subject}</b> → ${m.to.join(", ")}</li>`)}</ul>
      </section>` : null}
    </main>`;
}
