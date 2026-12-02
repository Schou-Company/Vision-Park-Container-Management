import { html } from "../../vendor/preact-htm.js";
import { CONFIG } from "../config.js";
import { useStore } from "../store.js";
import { S, G, AT_GATE_STATUSES } from "../model.js";
import { TopBar, LoadError, Kpis } from "../ui.js";
import { userName, signOut, hasRole } from "../auth.js";

const TILES = [
  { href: "#/driver", role: "driver", title: "Driver", sub: "Move containers between the yard and the gates" },
  { href: "#/gate", role: "gate", title: "Gate", sub: "Start, pause and finish emptying" },
  { href: "#/management", role: "management", title: "Management", sub: "Overview, transfers, manual add, gates" },
  { href: "#/kiosk", role: "kiosk", title: "Kiosk", sub: "Live gate board for a wall screen" },
];

export function Home() {
  const s = useStore();
  const cnt = (...st) => s.containers.filter((c) => st.includes(c.status)).length;
  const tiles = TILES.filter((t) => hasRole(t.role));
  return html`<${TopBar} title="Vision Park Containers" />
    <main class="page">
      <${LoadError} />
      ${hasRole("management") && s.needsReview
        ? html`<a class="banner warn block-link" href="#/review">${s.needsReview} forwarder receipt${s.needsReview > 1 ? "s" : ""} need${s.needsReview > 1 ? "" : "s"} a manual check →</a>`
        : null}
      <${Kpis} items=${[
        { label: "On premises", value: s.containers.length },
        { label: "Ready", value: cnt(S.READY), tone: "ready" },
        { label: "At gates", value: cnt(...AT_GATE_STATUSES), tone: "occupied" },
        { label: "Free gates", value: s.gates.filter((g) => g.gate_status === G.EMPTY).length, tone: "free" },
      ]} />
      <nav class="home-tiles" aria-label="Views">
        ${tiles.map((t) => html`<a key=${t.href} class="home-tile" href=${t.href}><span class="ht-title">${t.title}</span><span class="ht-sub">${t.sub}</span></a>`)}
      </nav>
      ${!tiles.length ? html`<p class="muted">Your account has no Vision Park role yet - ask an administrator.</p>` : null}
      <footer class="home-foot muted small">
        <span>Signed in as ${userName()}</span>
        <button type="button" class="linkish" onClick=${signOut}>Sign out</button>
        ${CONFIG.documentationUrl ? html`<a href=${CONFIG.documentationUrl} target="_blank" rel="noopener">Documentation</a>` : null}
        ${hasRole("management") ? html`<a href="#/review">Intake</a><a href="#/system">System</a>` : null}
        ${hasRole("admin") ? html`<a href="#/admin">Admin</a>` : null}
      </footer>
    </main>`;
}
