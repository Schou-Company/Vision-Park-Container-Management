// Kiosk – full-screen live gate board.
import { html, useEffect } from "../../vendor/preact-htm.js";
import { CONFIG } from "../config.js";
import { useStore, setPollInterval, resetPollInterval, refresh } from "../store.js";
import { G, gateTone, gateLabel, fmtTime, fmtAgo } from "../model.js";
import { SyncIndicator, useNow } from "../ui.js";

const LEGEND = [G.EMPTY, G.DRIVING_TO, G.OCCUPIED, G.BEING_EMPTIED, G.READY_PICKUP, G.BLOCKED];

const toggleFullscreen = () =>
  document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.();

export function Kiosk() {
  const s = useStore();
  const now = useNow(15000);
  useEffect(() => {
    setPollInterval(CONFIG.kioskPollSeconds);
    refresh();
    return resetPollInterval;
  }, []);

  const byTitle = new Map(s.gates.map((g) => [g.Title, g]));
  const placed = new Set(CONFIG.kioskColumns.flat());
  const extra = s.gates.filter((g) => !placed.has(g.Title)).map((g) => g.Title);
  const cols = extra.length ? [...CONFIG.kioskColumns, extra] : CONFIG.kioskColumns;
  const rows = Math.max(...cols.map((c) => c.length));

  return html`<div class="kiosk">
    <header class="k-head">
      <a href="#/" class="k-home">Vision Park</a>
      <ul class="k-legend">${LEGEND.map((st) => html`<li class=${"t-" + gateTone(st)}><span class="sw"></span>${gateLabel(st)}</li>`)}</ul>
      <div class="k-right">
        <${SyncIndicator} />
        <span class="k-clock">${fmtTime(now)}</span>
        <button type="button" class="btn sm ghost on-dark" onClick=${toggleFullscreen} aria-label="Toggle full screen">Full screen</button>
      </div>
    </header>
    <div class="k-grid" style=${`grid-template-columns: repeat(${cols.length}, 1fr)`}>
      ${cols.map((col, i) => html`<div key=${i} class="k-col" style=${`grid-template-rows: repeat(${rows}, 1fr)`}>
        ${col.map((t) => {
          const g = byTitle.get(t);
          if (!g) return html`<div key=${t} class="k-tile t-neutral missing"><span class="k-no">${t}</span><span class="k-st">Not in gate list</span></div>`;
          return html`<div key=${t} class=${"k-tile t-" + gateTone(g.gate_status)}>
            <span class="k-no">${g.Title}</span>
            <span class="k-c">${g.container || ""}</span>
            <span class="k-st">${gateLabel(g.gate_status)}${g.timestamp && g.gate_status !== G.EMPTY ? ` · ${fmtAgo(g.timestamp, now)}` : ""}</span>
          </div>`;
        })}
      </div>`)}
    </div>
  </div>`;
}
