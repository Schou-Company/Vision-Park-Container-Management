// Gate view – tablet or PC at a gate. Start, pause, resume and finish emptying.
import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { CONFIG } from "../config.js";
import { useStore } from "../store.js";
import { S, G, GATE_VIEW_STATUSES, gateTone, gateLabel, emptyingHours, fmtHours, fmtShort } from "../model.js";
import { TopBar, LoadError, StatusChip, ActionButton, Segmented, Fact, useNow, local, StaffPicker } from "../ui.js";
import * as A from "../actions.js";

const LAST_GATE = "vp.lastGate";

export function GateSelect() {
  const s = useStore();
  const last = local.get(LAST_GATE);
  return html`<${TopBar} title="Gate" />
    <main class="page">
      <${LoadError} />
      ${last ? html`<a class="btn primary big block continue" href=${"#/gate/" + encodeURIComponent(last)}>Continue at gate ${last}</a>` : null}
      <h2 class="section-title">Choose your gate</h2>
      ${!s.loaded ? html`<p class="muted">Loading gates…</p>` : null}
      <div class="gate-grid">
        ${s.gates.map((g) => html`<a key=${g.id} class=${"gate-tile t-" + gateTone(g.gate_status)} href=${"#/gate/" + encodeURIComponent(g.Title)}>
          <span class="gt-no">${g.Title}</span>
          <span class="gt-sub">${gateLabel(g.gate_status)}</span>
          ${g.container ? html`<span class="gt-c">${g.container}</span>` : null}
        </a>`)}
      </div>
    </main>`;
}

export function GateDetail({ gate }) {
  const s = useStore();
  useEffect(() => local.set(LAST_GATE, gate), [gate]);
  const g = s.gates.find((x) => x.Title === gate);
  const items = s.containers.filter((c) => c.gate === gate && GATE_VIEW_STATUSES.includes(c.status));
  return html`<${TopBar} title=${"Gate " + gate} back="#/gate">
      <${StaffPicker} />
      ${g ? html`<span class=${"chip t-" + gateTone(g.gate_status)}>${gateLabel(g.gate_status)}</span>` : null}
    <//>
    <main class="page narrow">
      <${LoadError} />
      ${g?.gate_status === G.BLOCKED ? html`<div class="banner warn">This gate is blocked. ${g.comment}</div>` : null}
      ${!s.loaded ? html`<p class="muted">Loading…</p>`
        : items.length ? items.map((c) => html`<${GateContainerCard} key=${c.id} c=${c} />`)
        : html`<p class="empty">No containers at gate ${gate} right now.</p>`}
    </main>`;
}

export function GateContainerCard({ c }) {
  const now = useNow(30000);
  const hours = emptyingHours(c, c.status === S.EMPTIED ? c.finished_emptying : now);
  let body;
  switch (c.status) {
    case S.PLACED:
      body = html`<${ActionButton} size="big block" onClick=${() => A.startEmptying(c)} success=${`Started emptying ${c.container_number}`}>Start emptying<//>`;
      break;
    case S.BEING_EMPTIED:
      body = html`<${FinishForm} c=${c} />
        ${!c.emptying_paused ? html`<div class="pause-row">
          <${ActionButton} tone="ghost" onClick=${() => A.pauseEmptying(c)} success=${`Paused ${c.container_number}`}>Pause emptying<//>
          <span class="muted small">Only once per container – for overnight, weekends and similar long breaks.</span>
        </div>` : null}`;
      break;
    case S.PAUSED:
      body = html`<${ActionButton} size="big block" onClick=${() => A.resumeEmptying(c)} success=${`Resumed ${c.container_number}`}>Resume emptying<//>`;
      break;
    case S.DRIVING_TO:
      body = html`<p class="muted">A truck is bringing this container to the gate.</p>`;
      break;
    case S.EMPTIED:
      body = html`<p class="muted">Emptied – waiting for a truck to pick it up.</p>`;
      break;
  }
  return html`<article class="panel gc">
    <div class="gc-head">
      <div>
        <div class="cno big">${c.container_number}</div>
        <div class="muted">${[c.Title && "PO " + c.Title, c.forwarder].filter(Boolean).join(" · ")}</div>
      </div>
      <${StatusChip} status=${c.status} />
    </div>
    <dl class="facts">
      <${Fact} label="Placed at gate">${fmtShort(c.placed_at_gate)}<//>
      <${Fact} label="Started emptying">${fmtShort(c.started_emptying)}<//>
      <${Fact} label="Paused">${fmtShort(c.emptying_paused)}<//>
      <${Fact} label="Resumed">${fmtShort(c.emptying_resumed)}<//>
      <${Fact} label=${c.status === S.EMPTIED ? "Emptying time" : "Emptying for"}>${hours != null ? fmtHours(hours) : ""}<//>
      <${Fact} label="Notes">${c.incoming_notes}<//>
    </dl>
    ${body}
  </article>`;
}

export function FinishForm({ c, onDone }) {
  const [people, setPeople] = useState(c.number_of_people || null);
  const [loading, setLoading] = useState(c.loading_type || null);
  const [method, setMethod] = useState(c.emptying_method || null);
  const ready = people && loading && method;
  const peopleOptions = Array.from({ length: CONFIG.maxPeople }, (_, i) => i + 1);
  return html`<div class="finish">
    <${Segmented} label="Number of people emptying" options=${peopleOptions} value=${people} onChange=${setPeople} />
    <${Segmented} label="Loading type" options=${CONFIG.loadingTypes} value=${loading} onChange=${setLoading} />
    <${Segmented} label="Emptying method" options=${CONFIG.emptyingMethods} value=${method} onChange=${setMethod} />
    <${ActionButton} tone="success" size="big block" disabled=${!ready}
      onClick=${() => A.finishEmptying(c, { people, loadingType: loading, method })}
      success=${`${c.container_number} marked as emptied`} onDone=${onDone}>
      ${ready ? "Finished emptying" : "Fill in all three to finish"}
    <//>
  </div>`;
}
