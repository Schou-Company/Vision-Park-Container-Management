// Driver view – used on the Android tablet in the truck.
import { html, useState, useRef } from "../../vendor/preact-htm.js";
import { CONFIG } from "../config.js";
import { useStore } from "../store.js";
import { S, G, AT_GATE_STATUSES, statusSince, fmtAgo, fmtShort, gateLabel, compressImage } from "../model.js";
import { TopBar, LoadError, StatusChip, Kpis, ActionButton, Fact, useNow, toast, StaffPicker } from "../ui.js";
import * as A from "../actions.js";

const GROUPS = [
  [S.REQUESTED_TRANSFER, "Transfer requested"],
  [S.EMPTIED, "Emptied – pick up from gate"],
  [S.READY, "Ready – take to a gate"],
  [S.DRIVING_TO, "Driving to gate"],
  [S.DRIVING_FROM, "Driving from gate"],
];
const GATE_WORD = {
  [S.REQUESTED_TRANSFER]: "At gate",
  [S.EMPTIED]: "At gate",
  [S.DRIVING_TO]: "To gate",
  [S.DRIVING_FROM]: "From gate",
};

const count = (cs, ...st) => cs.filter((c) => st.includes(c.status)).length;

export function DriverList() {
  const s = useStore();
  const now = useNow(30000);
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const match = (c) => !needle || c.container_number.toLowerCase().includes(needle) || c.Title.toLowerCase().includes(needle);
  const gateStatus = (t) => s.gates.find((g) => g.Title === t)?.gate_status;
  const visible = s.containers.filter((c) => GROUPS.some(([st]) => st === c.status) && match(c));

  return html`<${TopBar} title="Driver"><${StaffPicker} /><//>
    <main class="page">
      <${LoadError} />
      <${Kpis} items=${[
        { label: "On premises", value: s.containers.length },
        { label: "At gates", value: count(s.containers, ...AT_GATE_STATUSES) },
        { label: "Ready for a gate", value: count(s.containers, S.READY), tone: "ready" },
        { label: "Driving to gate", value: count(s.containers, S.DRIVING_TO), tone: "enroute" },
        { label: "Emptied, waiting", value: count(s.containers, S.EMPTIED), tone: "pickup" },
        { label: "Driving from gate", value: count(s.containers, S.DRIVING_FROM), tone: "enroute" },
      ]} />
      <input class="search" type="search" placeholder="Search container or PO number" aria-label="Search container or PO number"
        value=${q} onInput=${(e) => setQ(e.target.value)} />
      ${!s.loaded ? html`<p class="muted">Loading containers…</p>` : null}
      ${GROUPS.map(([status, label]) => {
        const items = visible
          .filter((c) => c.status === status)
          .sort((a, b) => (Date.parse(statusSince(a)) || 0) - (Date.parse(statusSince(b)) || 0));
        return items.length
          ? html`<section class="group" key=${status}>
              <h2>${label} <span class="count">${items.length}</span></h2>
              <div class="cards">
                ${items.map((c) => html`<${DriverCard} key=${c.id} c=${c} now=${now} reqGateStatus=${gateStatus(c.requested_gate)} />`)}
              </div>
            </section>`
          : null;
      })}
      ${s.loaded && !visible.length ? html`<p class="empty">${needle ? "No match." : "Nothing to move right now."}</p>` : null}
    </main>`;
}

function DriverCard({ c, now, reqGateStatus }) {
  const since = statusSince(c);
  const reqBlocked = [S.READY, S.REQUESTED_TRANSFER].includes(c.status) && c.requested_gate && reqGateStatus !== G.EMPTY;
  return html`<a class=${"card" + (reqBlocked ? " has-warn" : "")} href=${"#/driver/" + c.id}>
    <div class="card-top">
      <span class="cno">${c.container_number || "(no number)"}</span>
      <${StatusChip} status=${c.status} />
    </div>
    <div class="card-meta">
      ${c.Title ? html`<span>PO ${c.Title}</span>` : null}
      ${c.gate && GATE_WORD[c.status] ? html`<span>${GATE_WORD[c.status]} <b>${c.gate}</b></span>` : null}
      ${c.requested_gate && c.status !== S.EMPTIED && c.status !== S.DRIVING_FROM
        ? html`<span>Requested gate <b>${c.requested_gate}</b></span>` : null}
      ${since ? html`<span class="muted">${fmtAgo(since, now)}</span>` : null}
    </div>
    ${reqBlocked ? html`<div class="warn-line">Requested gate ${c.requested_gate} is ${gateLabel(reqGateStatus).toLowerCase()}</div>` : null}
  </a>`;
}

export function DriverDetail({ id }) {
  const s = useStore();
  const [picked, setPicked] = useState(null);
  const c = s.containers.find((x) => x.id === id);
  const back = () => { location.hash = "#/driver"; };

  if (!s.loaded) {
    return html`<${TopBar} title="Container" back="#/driver" /><main class="page narrow"><${LoadError} /><p class="muted">Loading…</p></main>`;
  }
  if (!c) {
    return html`<${TopBar} title="Container" back="#/driver" />
      <main class="page narrow"><p class="empty">This container is no longer active.</p>
      <a class="btn primary big block" href="#/driver">Back to the list</a></main>`;
  }

  const needsGate = [S.READY, S.REQUESTED_TRANSFER, S.DRIVING_TO].includes(c.status);
  const reqGate = s.gates.find((g) => g.Title === c.requested_gate);
  const reqWarn = [S.READY, S.REQUESTED_TRANSFER].includes(c.status) && c.requested_gate && reqGate && reqGate.gate_status !== G.EMPTY;
  const defaultGate = c.status === S.DRIVING_TO ? c.gate : reqGate && !reqWarn ? c.requested_gate : "";
  const chosen = picked ?? defaultGate;

  let action;
  switch (c.status) {
    case S.READY:
    case S.REQUESTED_TRANSFER:
      action = html`<${ActionButton} size="big block" disabled=${!chosen} onClick=${() => A.driveToGate(c, chosen)}
        success=${`${c.container_number}: driving to gate ${chosen}`}>
        ${chosen ? `Picked up – driving to gate ${chosen}` : "Choose a gate first"}<//>`;
      break;
    case S.DRIVING_TO:
      action = html`<${ActionButton} size="big block" tone="success" disabled=${!chosen} onClick=${() => A.placedAtGate(c, chosen)}
        success=${`${c.container_number} placed at gate ${chosen}`} onDone=${back}>
        ${chosen ? `Placed at gate ${chosen}` : "Choose a gate first"}<//>`;
      break;
    case S.EMPTIED:
      action = html`<${ActionButton} size="big block" onClick=${() => A.pickedFromGate(c)}
        success=${`${c.container_number} picked up from gate ${c.gate}`}>Picked up from gate ${c.gate}<//>`;
      break;
    case S.DRIVING_FROM:
      action = html`<${ActionButton} size="big block" tone="success" onClick=${() => A.droppedForReturn(c)}
        success=${`${c.container_number} placed for return`} onDone=${back}>Empty container placed for return to depot<//>`;
      break;
    default:
      action = html`<p class="muted">Nothing for the driver to do – this container is "${c.status}".</p>`;
  }

  return html`<${TopBar} title=${c.container_number} back="#/driver" />
    <main class="page narrow">
      <section class="panel">
        <div class="gc-head">
          <div>
            <div class="cno big">${c.container_number}</div>
            <div class="muted">${[c.Title && "PO " + c.Title, c.forwarder].filter(Boolean).join(" · ")}</div>
          </div>
          <${StatusChip} status=${c.status} />
        </div>
        <dl class="facts">
          <${Fact} label="Arrived">${fmtShort(c.dropped_by_forwarder)}<//>
          <${Fact} label="Requested gate">${c.requested_gate}<//>
          <${Fact} label=${GATE_WORD[c.status] || "Gate"}>${c.gate}<//>
          <${Fact} label="Transfer requested">${c.status === S.REQUESTED_TRANSFER ? fmtShort(c.requested_transfer) : ""}<//>
          <${Fact} label="Emptied">${fmtShort(c.finished_emptying)}<//>
          <${Fact} label="Notes">${c.incoming_notes}<//>
        </dl>
      </section>
      ${reqWarn ? html`<div class="banner warn">Requested gate ${c.requested_gate} is ${gateLabel(reqGate.gate_status).toLowerCase()} – choose another gate.</div>` : null}
      ${needsGate ? html`<section class="panel">
          <h3>${c.status === S.DRIVING_TO ? "Gate (change it if you have to)" : "Choose a gate"}</h3>
          <${GatePicker} c=${c} value=${chosen} onChange=${setPicked} />
        </section>` : null}
      <div class="actions">${action}</div>
      ${c.status === S.DRIVING_TO ? html`<${PhotoCapture} c=${c} />` : null}
    </main>`;
}

function GatePicker({ c, value, onChange }) {
  const s = useStore();
  const mineTitle = c.status === S.DRIVING_TO ? c.gate : null;
  const options = s.gates.filter((g) =>
    g.Title === mineTitle || (g.Title !== c.gate && (g.gate_status === G.EMPTY || g.gate_status === G.DRIVING_TO)));
  if (!options.length) return html`<p class="warn-line">No free gates right now.</p>`;
  return html`<div class="picker">
    ${options.map((g) => {
      const mine = g.Title === mineTitle;
      const other = !mine && g.gate_status === G.DRIVING_TO;
      const on = value === g.Title;
      return html`<button type="button" key=${g.id} class=${`pick ${other ? "t-enroute" : "t-free"}${on ? " on" : ""}`}
          aria-pressed=${on} onClick=${() => onChange(g.Title)}>
        <span class="pick-no">${g.Title}</span>
        <span class="pick-sub">${mine ? "Your gate" : other ? "Another truck en route" : "Free"}</span>
        ${g.Title === c.requested_gate ? html`<span class="pick-tag">Requested</span>` : null}
      </button>`;
    })}
  </div>`;
}

function PhotoCapture({ c }) {
  const [photo, setPhoto] = useState(null);
  const input = useRef(null);
  const onFile = async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    try {
      setPhoto(await compressImage(file));
    } catch (err) {
      toast(`Could not read the photo: ${err.message}`, "error");
    }
  };
  return html`<section class="panel">
    <h3>Not fully loaded?</h3>
    <p class="muted">Take a photo – it's emailed to ${CONFIG.emails.notFullyLoadedPhoto.to.join(", ")}.</p>
    <input ref=${input} type="file" accept="image/*" capture="environment" hidden onChange=${onFile} />
    ${photo
      ? html`<img class="photo" src=${photo.url} alt=${`Photo of container ${c.container_number}`} />
          <div class="row">
            <button type="button" class="btn ghost big" onClick=${() => input.current.click()}>Retake</button>
            <${ActionButton} size="big" onClick=${() => A.sendNotFullyLoadedPhoto(c, photo)} success="Photo sent" onDone=${() => setPhoto(null)}>Send photo<//>
          </div>`
      : html`<button type="button" class="btn secondary big block" onClick=${() => input.current.click()}>Take photo</button>`}
  </section>`;
}
