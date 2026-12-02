import { html, render, useState, useEffect } from "../vendor/preact-htm.js";
import { initAuth, signIn, hasRole } from "./auth.js";
import { api } from "./api.js";
import { loadConfig } from "./config.js";
import { startLive } from "./store.js";
import { Toasts } from "./ui.js";
import { Home } from "./views/home.js";
import { DriverList, DriverDetail } from "./views/driver.js";
import { GateSelect, GateDetail } from "./views/gate.js";
import { Management } from "./views/management.js";
import { Kiosk } from "./views/kiosk.js";
import { System } from "./views/system.js";
import { Review } from "./views/review.js";
import { Admin } from "./views/admin.js";

// Routes: #/  #/driver  #/driver/<id>  #/gate  #/gate/<title>  #/management  #/kiosk  #/review  #/system  #/admin
function useRoute() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const f = () => setHash(location.hash);
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  return hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
}

const NEEDS = { driver: ["driver"], gate: ["gate"], management: ["management"], kiosk: ["kiosk"], review: ["management"],
  system: ["management"], admin: ["admin"] };

function App() {
  const [view, arg] = useRoute();
  useEffect(() => window.scrollTo(0, 0), [view, arg]);
  if (NEEDS[view] && !hasRole(...NEEDS[view])) {
    return html`<${Splash}><p>Your account doesn't have access to this page.</p><a class="btn primary" href="#/">Home</a><//>`;
  }
  let page;
  switch (view) {
    case "driver": page = arg ? html`<${DriverDetail} key=${arg} id=${arg} />` : html`<${DriverList} />`; break;
    case "gate": page = arg ? html`<${GateDetail} key=${arg} gate=${arg} />` : html`<${GateSelect} />`; break;
    case "management": page = html`<${Management} />`; break;
    case "kiosk": page = html`<${Kiosk} />`; break;
    case "review": page = html`<${Review} />`; break;
    case "system": case "diagnostics": page = html`<${System} />`; break;
    case "admin": page = html`<${Admin} />`; break;
    default: page = html`<${Home} />`;
  }
  return html`${page}<${Toasts} />`;
}

const Splash = ({ children }) => html`<main class="splash"><div class="splash-card"><h1>Vision Park Containers</h1>${children}</div></main>`;

async function boot() {
  const root = document.getElementById("app");
  let signedIn;
  try {
    signedIn = await initAuth();
  } catch (e) {
    console.error(e);
    render(html`<${Splash}><p class="err-text">Sign-in failed: ${e.message}</p><button class="btn primary big" onClick=${signIn}>Try again</button><//>`, root);
    return;
  }
  if (!signedIn) {
    render(html`<${Splash}><p>Sign in to continue.</p><button class="btn primary big block" onClick=${signIn}>Sign in</button><//>`, root);
    return;
  }
  try {
    await loadConfig(api);
  } catch (e) {
    render(html`<${Splash}><p class="err-text">Could not reach the server: ${e.message}</p><button class="btn primary big" onClick=${() => location.reload()}>Retry</button><//>`, root);
    return;
  }
  // A kiosk-only account (wall screen) goes straight to the board.
  if (!location.hash && hasRole("kiosk") && !hasRole("driver", "gate", "management")) location.hash = "#/kiosk";
  render(html`<${App} />`, root);
  startLive();
}

boot();
