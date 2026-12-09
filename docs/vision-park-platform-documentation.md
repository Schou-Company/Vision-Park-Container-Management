# Vision Park Container Platform

Handover documentation. It describes the platform as built in the code on 2026-12-09.

| | |
|---|---|
| System | Vision Park container platform (`visionpark`) |
| Purpose | Track sea containers at Vision Park from the forwarder's drop until the empty container is returned |
| Replaces | SharePoint lists, Logic App `VisionPark-ContainerDrop-AI`, Power Automate flows STEP1 and STEP2, the Power App, and local scripts |
| Runs on | One Docker container on the company Ubuntu server |
| Depends on | Company Postgres, company Keycloak, Microsoft 365 (shipping@ mailbox, via Graph) |
| Code | Repository `vision_park_platform` |
| Business owner | *to be filled in* |
| Technical owner | *to be filled in* |

## Contents

1. [Overview](#1-overview)
2. [Users and roles](#2-users-and-roles)
3. [Basic flow](#3-basic-flow)
4. [Mail intake](#4-mail-intake)
5. [Data and reporting](#5-data-and-reporting)
6. [Error handling](#6-error-handling)
7. [Monitoring](#7-monitoring)
8. [Operations](#8-operations)
9. [Troubleshooting](#9-troubleshooting)
10. [Known issues and limitations](#10-known-issues-and-limitations)
11. [Reference](#11-reference)

---

## 1 Overview

The platform is **one application** that does three jobs:

1. **Intake.** Every minute it reads the forwarders' receipt mails ("Transportkvittering") in shipping@, reads the PDF and creates the container.
2. **Tracking.** Drivers, gate workers and management use a web app on tablets, PCs and a wall screen (kiosk) to move each container through its steps.
3. **Notifications and reporting.** It sends the notification mails (for example "Container empty" to the forwarder) and gives Excel and Power BI read-only access to the data.

```
 forwarder mail                        web app (browser / tablet)
 shipping@ ──► intake (every minute)   driver · gate · management · kiosk · admin
               PDF → template parser          │  ▲
               → LLM fallback (optional)      │  │ live updates (Server-Sent Events)
               → manual review queue          ▼  │
                          │            ┌─────────────────────┐
                          └──────────► │  visionpark app     │ ──► notification mails (Graph)
                                       │  (FastAPI, 1 proc.) │
                                       └─────────┬───────────┘
                                                 │
                                       Postgres, schema "visionpark"
                                                 │
                                       reporting views ──► Excel / Power BI
```

### Components

| Part | What it is | Where in the code |
|---|---|---|
| API and workflow rules | Python, FastAPI. Every status change, gate update, history row and mail | `app/services/workflow.py`, `app/api/` |
| Mail intake | Background job inside the same process (APScheduler) | `app/scheduler.py`, `app/services/intake.py`, `app/services/graph_mail.py` |
| PDF parsers | Templates for Ancotrans and Fredericia Shipping, optional LLM fallback | `app/parsers/` |
| Database | Postgres tables, migrations (Alembic) and reporting views | `app/models.py`, `migrations/versions/` |
| Sign-in | Keycloak (OpenID Connect). The browser signs in, the server checks the token | `app/auth.py`, `web/js/auth.js` |
| Web app | Preact, no build step, served by the same app | `web/` |
| Settings editable in the app | Mail recipients, forwarders, kiosk layout and similar | `app/settings_store.py` (defaults), table `settings` |
| Legacy import | One-time import of the SharePoint history | `scripts/import_legacy.py` |
| Deployment guide | Postgres, Keycloak, M365, install, cutover | `deploy/ubuntu.md` |

### Design principles

- **One process.** API, web app, live updates and the intake job all run in one container with **one** uvicorn worker. The live updates are kept in memory, so this is required (see [Known issues and limitations](#10-known-issues-and-limitations)).
- **The server owns the rules.** The browser only asks for an action. The server checks the status, updates container and gate together, and writes the history.
- **One action = one database transaction**, with the container row locked. Two devices cannot act on the same container at the same time.
- **Mails never undo an action.** Mails are sent after the action is saved. A failed mail becomes a warning on screen.
- **Nothing is guessed.** A PDF that cannot be read completely goes to a person for review. No container is created from incomplete data.

---

## 2 Users and roles

Roles are Keycloak **client roles** on the client `visionpark-web`. The app expands them, so you only assign the highest role a person needs.

| Role | Gives access to | Includes |
|---|---|---|
| `driver` | Driver screens: drive to gate, placed at gate, picked from gate, dropped for return, "not fully loaded" photo | |
| `gate` | Gate screens: start, pause, resume and finish emptying | |
| `kiosk` | The kiosk board (wall screen, read-only) | |
| `management` | Management overview, add and edit containers, transfers, block, unblock and fix gates, intake review, system status, CSV export | driver, gate, kiosk |
| `admin` | Settings (mail recipients, forwarders, kiosk layout and more), staff names, gates, Retry and "Run now" for intake, test email | everything |

**Shared tablets and the kiosk** each have one Keycloak user per device (for example `vp-truck-01`, `vp-gate-17`, `vp-kiosk-01`) with exactly one role. Staff pick their own name on the tablet ("Working: …"). The history stores both the device account and the picked name.

The picked name is **trusted text**, not a sign-in. Permissions always come from the device account.

---

## 3 Basic flow

### Container lifecycle

```
 forwarder mail / manual add
            │
            ▼
        Ready ───────────────► Driving to gate ──► Placed at gate ──► Being emptied ⇄ Emptying paused
          ▲   (driver picks gate)        │              │                  │        (pause once)
          │                              │              │                  ▼
          │                              │              │               Emptied
          │                              │              │                  │  (driver picks it up)
          │                              │              ▼                  ▼
          │                              │      Requested transfer   Driving from gate
          │                              │      (management)               │
          │                              │              │                  ▼
          │                              └──◄───────────┘        Dropped for empty return  (final)
```

| Step | Status after the step | Who | Screen | What else happens |
|---|---|---|---|---|
| Forwarder mail read (or manual add) | **Ready** | intake / management | Intake, Management | History row `intake` or `addContainer` |
| Drive to gate | **Driving to gate** | driver | Driver | Gate shows "driving to gate". Not possible if the gate is blocked |
| Placed at gate | **Placed at gate** | driver | Driver | Gate shows "occupied". Mail **"Container placed at gate"** |
| Start emptying | **Being emptied** | gate | Gate | Gate shows "Being emptied". The person is stored |
| Pause / resume | **Emptying paused** / **Being emptied** | gate | Gate | Only **one** pause per container |
| Finish emptying | **Emptied** | gate | Gate | Number of people, loading type and method are stored. Gate shows "Ready for pickup". Mail **"Container empty"** to the forwarder. Mail **"Long emptying time"** if it took longer than `longEmptyingHours` (default 4 h, pause not counted) |
| Picked from gate | **Driving from gate** | driver | Driver | The gate becomes empty |
| Dropped for empty return | **Dropped for empty return** | driver | Driver | Final status. The container leaves the active screens. This replaces "archiving" |
| Request transfer | **Requested transfer** | management | Management | For a container that is placed at a gate. The driver then drives it to the new gate. The old gate is freed when the driver starts driving |
| Set requested gate | (still Ready) | management | Management | Suggests a gate to the driver |
| "Not fully loaded" photo | (no change) | driver | Driver | Photo mailed to the recipients in the `notFullyLoadedPhoto` setting |

### Gate states

A gate's state always follows the containers at it:

| Gate state | Meaning |
|---|---|
| `empty` | Free |
| `driving to gate` | A container is on its way |
| `occupied` | Container placed, or waiting for a transfer |
| `Being emptied` | Emptying in progress or paused |
| `Ready for pickup` | Emptied, waiting for the driver |
| `BLOCKED` | Blocked by management, with a reason. No container can be sent to it |

- **Unblock** and **Fix gate** do not just set the gate to "empty". They work out the correct state from the active containers.
- Use **Fix gate** whenever a gate looks wrong.

### Corrections

**Management → Edit** corrects data on a container: PO, container number, forwarder, notes, loading type, method, people, persons and every timestamp.

- **Status and gate cannot be edited.** They only change through the actions above, so container and gate stay in line.
- Every edit is written to the history with old and new values.

### Notification mails

| Mail | When | Default recipients (changeable under Admin) |
|---|---|---|
| Container placed at gate | Placed at gate | `maha@schou.com` (see [Known issues and limitations](#10-known-issues-and-limitations)) |
| Container empty | Finish emptying | To: Maersk and Ancotrans booking addresses. Bcc: marh@, shipping@, varemodtag01@ |
| Long emptying time | Finish emptying, above the limit | marh@, varemodtag01@ |
| Not fully loaded | Driver sends a photo | marh@ |

`EMAIL_MODE` controls what actually happens:

| `EMAIL_MODE` | Effect |
|---|---|
| `live` | Sent to the real recipients |
| `redirect` | Sent only to `EMAIL_REDIRECT_TO`, with "[TEST]" in the subject and the real recipients written in the body |
| `off` | Nothing is sent, only logged |

All mails are sent from `MAIL_SENDER` (shipping@) through Microsoft Graph.

---

## 4 Mail intake

The intake replaces the Logic App and the Power Automate flows.

### Step by step

Every `INTAKE_INTERVAL_SECONDS` (default 60):

1. **Fetch.** Read mails from the last `INTAKE_LOOKBACK_HOURS` (default 72) in the shipping@ Inbox that:
   - have attachments,
   - come from one of `INTAKE_SENDERS` (default `mail_agent@picit.dk`, `NoReply@ancotrans.dk`),
   - have a subject that contains `INTAKE_SUBJECT_CONTAINS` (default "Transportkvittering").
2. **Skip known mails.** A mail that is already in `intake_messages` (same internet message id) is skipped. This makes intake safe to run again and again.
3. **Store.** Every PDF attachment is saved under `DATA_DIR/pdf/YYYY/MM/` and recorded in `intake_documents`.
4. **Parse.**
   1. The **template parsers** (Ancotrans, Fredericia Shipping) try first. They read 5,807 of 5,817 archived receipts completely (99.8%).
   2. If no template reads the document completely, and the document is not **ambiguous** (contradicts itself), the **LLM fallback** is asked, if configured. Only the PDF text is sent. Scanned PDFs without text can't be read this way.
   3. Otherwise the document goes to **Needs review**.
5. **Apply** each order found in the PDF:
   - Delivered to Schou (delivery address contains "SCHOU"): a new container with status **Ready**, unless PO + container number already exists (then it's a **duplicate** and nothing changes).
   - Delivered elsewhere (customer drop): stored in `external_orders`, no container.
6. **Mailbox.** On success the mail is marked as read and moved to `INTAKE_ARCHIVE_FOLDER` ("VP Empty container reports"). On error the mail is marked **unread** and left in the Inbox.
7. Screens are told to refresh.

Each mail is handled in its own transaction. One bad mail never stops the others.

### Intake modes

| `INTAKE_MODE` | Reads mail | Creates containers | Touches the mailbox | Use |
|---|---|---|---|---|
| `off` | no | no | no | Intake switched off |
| `shadow` | yes (Inbox **and** archive folder) | no, only records what it *would* do | no | Side-by-side test against the Logic App |
| `live` | yes (Inbox) | yes | yes (read + move, or unread on error) | Normal operation |

Intake also stays off if Graph is not configured (`GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET`). The log then says "intake disabled".

### Document status

Shown under **Intake → Recent documents**.

| Status | Meaning | What to do |
|---|---|---|
| `created` | At least one new container created | Nothing |
| `duplicate` | All orders already existed | Nothing (normal when a forwarder sends the same receipt twice) |
| `non_schou` | Customer drop, stored in external orders | Nothing |
| `needs_review` | Parser could not read it completely or found a contradiction | Open the PDF, check the values, **Confirm** (creates the container) or **Dismiss** |
| `dismissed` | A person decided it needs nothing | Nothing |
| `shadow` | Shadow mode: the result is stored, nothing applied | Compare with the old system |
| `error` | Processing failed | See [Error handling](#6-error-handling) |

**Upload a receipt PDF** (Intake page, management) processes a PDF that arrived some other way, exactly as if it came by mail.

### Protection against running twice

| Protection | Stops |
|---|---|
| Scheduler setting `max_instances=1` | A new timer run starting while the previous one is still busy |
| In-process lock in `intake.run_once` | "Run now" and a timer run overlapping in the same app |
| Postgres advisory lock | Two copies of the app on the same database both processing the mailbox (timer runs only) |
| Unique keys (mail id, PO + container) | Duplicates, whatever else goes wrong |

---

## 5 Data and reporting

### Where data lives

| What | Where | Backed up by |
|---|---|---|
| All tables and views | Postgres, schema `visionpark` | Normal Postgres backup (`pg_dump -n visionpark`) |
| Receipt PDFs | `/srv/visionpark/data/pdf/...` on the server (`/data` inside the container) | **Must be included in the server's file backup** |
| Configuration and secrets | `/opt/visionpark/.env` on the server (chmod 600) | Store securely. Not in git |
| Application logs | Docker logs (`docker compose logs app`), 5 × 10 MB rotated | Not kept long-term |

### Tables

| Table | Contents |
|---|---|
| `containers` | One row per container (PO + container number unique). All timestamps, status, gate, people, method. `source` = email, manual or legacy_import |
| `container_events` | Append-only history: every action, who (account and picked name), when, from and to status, details |
| `gates` | Gates with state, current container, block reason, active flag |
| `intake_messages` | Every intake mail handled (processed or error) |
| `intake_documents` | Every PDF: parser used, status, extracted values, review info |
| `external_orders` | Customer drops found on receipts |
| `staff` | Names for the "who is working" picker |
| `settings` | Admin overrides of the business settings |

All times are stored in **UTC**. The reporting views add Copenhagen local time.

### Reporting (Excel and Power BI)

Connect with the PostgreSQL connector as the read-only role **`visionpark_reporting`**, schema `visionpark`.

| View | Contents |
|---|---|
| `v_containers` | One row per container, with hours waiting for gate, emptying hours (pause excluded), pause hours, hours waiting for pickup, turnaround |
| `v_container_events` | Every action with who and when (UTC and local) |
| `v_gate_daily` | Per gate per day: containers emptied, average emptying hours, person-hours |

- Power BI Service needs the on-premises data gateway for scheduled refresh.
- **Fallback without a database connection:** set `EXPORT_API_KEY` and use Excel → Data → From Web:
  `https://visionpark.schou.local/api/export/containers.csv?key=<key>&from=2026-01-01`
- The same CSV is available to signed-in management users without a key.

---

## 6 Error handling

### Principles

1. **Check, then change, in one transaction.** Every action locks the container row, checks that the status allows the action, then updates container, gate and history together. Either everything is saved or nothing is.
2. **Conflicts are expected, not errors.** If someone else changed the container first, the user gets a clear message ("… is already "Being emptied" – someone else updated it. The screen has been refreshed.") and the screen reloads.
3. **Mails after the commit.** A failed mail never undoes an action. The user sees a yellow warning naming the mail that was not sent.
   - Exception: the "not fully loaded" photo. There the mail *is* the action, so a failure is shown as an error.
4. **Intake isolates each mail.** An error in one mail is recorded, the mail is marked unread, and the next mail is processed.
5. **Incomplete is not created.** PDFs that can't be read completely go to the review queue, never straight into containers.

### What the user sees

The web app shows the result of every action as a short message (toast):

| Colour | When |
|---|---|
| Green | Success |
| Yellow | Conflict (someone else was faster, gate blocked, already exists), or the action worked but a mail was not sent |
| Red | Any other error, for example invalid input or the server unreachable ("No connection to the server – check the network.") |

### Server answers (HTTP status)

| Code | Meaning | Typical cause |
|---|---|---|
| 400 | Request not allowed by the business rules | Number of people out of range, unknown loading type, gate does not exist, invalid date in an edit, field that can't be edited |
| 401 | Not signed in or token invalid | Session expired. The browser goes to the Keycloak sign-in automatically |
| 403 | Missing role | Account lacks the role (for example Retry needs admin) |
| 404 | Not found | Container, gate or document id does not exist |
| 409 | Conflict | Status already changed by someone else, gate blocked, container with the same PO + number exists, document already reviewed, already paused once |
| 422 | Request data in the wrong shape | Missing or wrong field (normally a client bug) |
| 503 | Sign-in service unavailable | Server can't reach Keycloak to check the token |
| 500 | Unexpected error | Database down, bug. See the logs |

### Intake errors

| Situation | What happens | How it is resolved |
|---|---|---|
| Mail has no PDF | Mail recorded as `error`, marked unread, stays in the Inbox | Ask the forwarder to resend, or **Upload** the PDF by hand |
| Crash while processing a mail (for example the database is briefly down) | The transaction is rolled back, the mail is recorded as `error` and marked unread | Fix the cause, then an admin presses **Retry** on the message. The next run processes it again |
| App process dies in the middle of a run | Open transaction rolled back, advisory lock released by Postgres, no record of the mail | Picked up automatically on the next run |
| PDF incomplete or contradictory | Document `needs_review`. The mail counts as processed and is moved to the archive | Management confirms or dismisses it under Intake → Needs review |
| LLM endpoint fails or answers nonsense | Treated as "could not read" → `needs_review` | As above |
| Graph throttling (429, 503, 504) | Retried up to 5 times, waiting as Graph asks | Automatic |
| Graph error (for example 401 expired secret, 404 folder missing) | Whole run fails. The error is shown on the System page and in the log | Fix the configuration (see [Troubleshooting](#9-troubleshooting)) |
| Marking or moving the mail fails after successful processing | Containers are created. The mail stays in the Inbox but is never processed twice | Move the mail by hand if wanted |

**Retry** removes the error record so the next run sees the mail again. This only works if the mail is **still in the Inbox** and **newer than `INTAKE_LOOKBACK_HOURS`**. Otherwise use **Upload**.

### Sign-in errors

- If a token can't be refreshed, the browser starts a new Keycloak sign-in.
- If Keycloak itself is unreachable, sign-in fails with a message and a "Try again" button. API calls return 503.

### Live updates

- Screens get a small push message on every change (Server-Sent Events) and then reload the state.
- If the push connection drops, the browser reconnects every 5 seconds and meanwhile reloads every 15 seconds.
- With the push connection up, it still reloads every 60 seconds as a safety net.
- A screen also reloads when it becomes visible again and when the network comes back.

---

## 7 Monitoring

| Check | How | Healthy |
|---|---|---|
| Container health | Docker health check calls `/healthz` every 30 s (process up + database reachable) | `docker ps` shows `healthy`. `curl http://127.0.0.1:8000/healthz` → `{"ok":true}` |
| System page | Web app → **System** (management) | Database ok. Intake mode as expected. Last run recent. No last error. Needs-review count low |
| Recent emails | System page (admin): the last 20 mails as actually addressed | Expected recipients |
| Test email | System page (admin) → Test email | Arrives |
| Logs | `docker compose logs -f app` | "intake scheduled every 60s in live mode". No repeated `ERROR` lines |
| Review queue | Home and Intake pages show the number of documents waiting | Handled daily |

What to watch regularly:

- **Needs review** count: someone must handle these, or containers are missing on the screens.
- **Unread "Transportkvittering" mails in the shipping@ Inbox** older than a few minutes: these are intake errors.
- **Graph client secret expiry date** (Entra → App registrations → "Vision Park mail" → Certificates & secrets). When it expires, intake and all mails stop.

The System page's "last run" and "recent emails" are kept in memory and reset when the app restarts.

---

## 8 Operations

The full installation guide is `deploy/ubuntu.md` in the repository. This chapter covers daily operation.

### Install and update

```bash
cd /opt/visionpark
git pull
docker compose up -d --build        # database migrations run automatically on start
docker compose logs -f app          # check start-up
curl -s http://127.0.0.1:8000/healthz
```

- The container runs as uid 10001. The data folder must be writable for it.
- The app must be served over **HTTPS** through the reverse proxy. Without HTTPS, sign-in and the camera don't work in the browser.
- The proxy must have **buffering off** and a long read timeout, or live updates won't work (see the nginx example in `deploy/ubuntu.md`).
- **Never** run more than one worker or a second copy against the production database and mailbox.

### Configuration (.env)

Changes take effect after `docker compose up -d`.

| Variable | Purpose |
|---|---|
| `DATABASE_URL`, `DB_SCHEMA` | Postgres connection and schema (`visionpark`) |
| `DATA_PATH` | Host folder for PDFs (`/srv/visionpark/data`) |
| `KEYCLOAK_ISSUER`, `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_SCOPE` | Sign-in. Add `offline_access` to the scope for long-lived device sessions |
| `AUTH_DISABLED` | **Must be false in production.** True makes every request an admin |
| `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET` | Entra app registration for mail |
| `INTAKE_MAILBOX`, `MAIL_SENDER` | shipping@ |
| `INTAKE_MODE` | off, shadow or live |
| `INTAKE_INTERVAL_SECONDS`, `INTAKE_LOOKBACK_HOURS` | How often, and how far back |
| `INTAKE_SENDERS`, `INTAKE_SUBJECT_CONTAINS`, `INTAKE_ARCHIVE_FOLDER` | Which mails are read and where they are moved |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Optional LLM fallback (any OpenAI-compatible endpoint). Empty = off |
| `EMAIL_MODE`, `EMAIL_REDIRECT_TO` | live, redirect or off |
| `EXPORT_API_KEY` | Enables the CSV export with a key |
| `TIMEZONE`, `LOG_LEVEL`, `DOCUMENTATION_URL` | Misc. `DOCUMENTATION_URL` can point to this page |

A misspelt variable name in `.env` is silently ignored and the default is used. Check the System page after changes.

### Business settings (in the app)

**Admin → Settings** (admin only), stored in the database, effective immediately on all screens:

- mail recipients per mail type
- long emptying limit (hours)
- forwarders and default forwarder, default PO prefix
- notes suggestions, loading types, emptying methods, maximum number of people
- kiosk layout (gate columns)
- forwarder name mapping

**Admin → Staff** manages the names on the tablets. **Admin → Gates** adds, renames and deactivates gates.

### Regular tasks

| Task | Who | How often |
|---|---|---|
| Handle the intake review queue | Management | Daily |
| Check for unread receipt mails in the shipping@ Inbox | Management / IT | Daily |
| Renew the Graph client secret before it expires, update `.env`, restart | IT (M365 admin) | Before the expiry date |
| Check backups of the `visionpark` schema **and** the PDF folder | IT | As per backup policy |
| After a `pypdf` upgrade, re-run the parser validation (`scripts/validate_parsers.py`) | Developer | On upgrade |
| Keep Keycloak device users and roles up to date | IT | When devices change |
| Rotate `EXPORT_API_KEY` if it may have leaked | IT | As needed |

### Development and tests

```bash
pip install -r requirements-dev.txt
pytest                      # workflow, intake and parser tests (SQLite, no services needed)
```

- Local run without Keycloak, Postgres or M365: set `AUTH_DISABLED=true` and `EMAIL_MODE=off`, then `alembic upgrade head`, `python -m scripts.seed_demo` and `uvicorn app.main:app --reload`.
- Any table change needs a new Alembic migration in `migrations/versions/`.

---

## 9 Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| A forwarder mail arrived but no container appears | Mail not matched (sender or subject), document in **Needs review**, **duplicate**, **non_schou**, or intake not `live` | Intake → Recent messages / documents. Check `INTAKE_MODE`, `INTAKE_SENDERS`, `INTAKE_SUBJECT_CONTAINS` on the System page |
| Receipt mail stays **unread** in the Inbox | Intake error for that mail | Intake → Recent messages shows the error. Fix the cause, then an admin presses **Retry**. If older than the lookback window, **Upload** the PDF |
| App was down for more than 72 hours | Mails older than `INTAKE_LOOKBACK_HOURS` are not fetched | Temporarily raise `INTAKE_LOOKBACK_HOURS`, restart, lower it again afterwards. Or upload the PDFs |
| System page: "Graph 401 …" or "invalid_client" | Client secret expired or wrong | New secret in Entra, update `GRAPH_CLIENT_SECRET`, `docker compose up -d` |
| "Graph 403 … Access is denied" | Application access policy or permissions don't cover the mailbox | Check `Test-ApplicationAccessPolicy` and admin consent (`deploy/ubuntu.md` step 3) |
| "Mail folder 'VP Empty container reports' not found" | Archive folder renamed or deleted | Recreate it (top level or directly under Inbox), or change `INTAKE_ARCHIVE_FOLDER` |
| Log says "intake disabled" / "intake is off" | Graph not configured, or `INTAKE_MODE=off` | Fill in `.env`, restart |
| Notification mails don't arrive | `EMAIL_MODE` is redirect or off, Graph problem, or the recipient list is wrong | System page: mail mode and recent emails. Admin → Test email. Check Admin → Settings → emails |
| Yellow "The … email was not sent" warning | Graph error while sending | The action itself is saved. **Send the mail manually** if it matters (for example "Container empty"). Then fix the cause |
| "Someone else updated it" | Two people acted on the same container | Normal. The screen is refreshed. Check the current status |
| "Gate X is blocked" | Gate blocked by management | Pick another gate, or unblock it (management) |
| A gate shows the wrong state or container | Data drift, for example after a manual database fix or import | Management → gate → **Fix gate** |
| A container is in the wrong status (wrong button pressed) | No undo in the app (see [Known issues and limitations](#10-known-issues-and-limitations)) | An admin with database access corrects `status` and `status_id` in `containers`, then uses **Fix gate**. Write down why |
| Screens only update every 15 seconds, or not at all | Live connection blocked by the proxy | Reverse proxy: `proxy_buffering off`, `proxy_read_timeout 1h` |
| "No connection to the server" | Network, proxy or app down | Check Wi-Fi, then `docker ps` and `/healthz` on the server |
| Sign-in loop or "Sign-in failed" | Redirect URI mismatch in Keycloak, not on HTTPS, Keycloak down | Check the `visionpark-web` client (redirect URIs, web origins, PKCE S256). Open the app via `https://` |
| "Your account doesn't have access to this page" | Role missing | Assign the role in Keycloak, then sign out and in again |
| Tablet asks for a password every day | Keycloak session too short | Longer SSO session, or offline tokens (`deploy/ubuntu.md` step 2.6) |
| "Sign-in service unavailable" (503) | Server can't reach Keycloak | Check Keycloak and the network from the server |
| Container won't start or restarts in a loop | Database unreachable, wrong `DATABASE_URL`, or a failed migration | `docker compose logs app`. Migrations run before the web server starts |
| "Container X with PO Y already exists" | Same PO + container number already in the database | Search for it in Management. It may be finished or from the import |
| "Long emptying time" mail for a container that was quick | Wrong start or finish timestamp | Management → Edit → correct the time (logged) |

---

## 10 Known issues and limitations

Known at the time of writing. Each item includes the workaround.

### Functional

1. **No undo for a status change.** If a driver or gate worker presses the wrong button, the app has no way to move the container back. Status and gate can't be edited.
   - Workaround: a database correction by an admin, then **Fix gate**.
   - Possible improvement: a management "correct status" action that writes a history row.
2. **Failed notification mails are not resent.** A failed mail is only shown as a warning (and logged). There is no queue or retry. This matters most for "Container empty", which tells the forwarder to pick up the container.
   - Workaround: send it manually.
3. **Retry only works inside the lookback window.** Retry only works while the mail is still in the Inbox and is newer than `INTAKE_LOOKBACK_HOURS` (72 h).
   - Workaround: Upload the PDF.
4. **Only one pause per emptying.** Emptying hours subtract that single pause.
5. **Emptying at a blocked gate.** Starting or finishing emptying of a container standing at a blocked gate sets the gate state to "Being emptied" or "Ready for pickup". This removes the BLOCKED state, although the block reason text stays. Decide whether that is the wanted behaviour.
6. **The "not fully loaded" photo is logged even if its mail fails.** The history row is saved before the mail is sent. Sending again after an error leaves two history rows.
7. **Customer-drop detection is a text rule.** An order counts as Schou's when the delivery address contains "SCHOU". Anything else goes to `external_orders`.
8. **Scanned PDFs** (no text layer) can't be read by the templates or the LLM. They always go to Needs review.
9. **Possible wrong recipient.** The "Container placed at gate" mail goes to `maha@schou.com`, while every other mail uses `marh@schou.com`. This was copied from the Power App and may be a typo. Check it and correct it under Admin → Settings.

### Technical

10. **One worker only.** Live updates and the intake job run inside the process. More workers or a second copy break live updates between devices. The intake has safeguards against double processing. Scaling out would need a shared message channel (for example Postgres LISTEN/NOTIFY).
11. **"Run now" skips the advisory lock.** The admin "Run now" button calls the intake directly, without the Postgres advisory lock. With two app copies on one database it could overlap the other copy's run. The unique keys still prevent duplicates. Low priority.
12. **The Retry button is shown to all management users**, but the server requires admin. Non-admin managers get a 403 "Needs role: admin".
13. **In-memory status.** The System page's intake status and the recent-emails list reset on restart.
14. **Slow mail sending slows buttons.** Mails are sent inside the request after saving. A slow or throttled Graph makes the button wait. The action itself is already saved.
15. **Export key in the URL.** `EXPORT_API_KEY` is passed as `?key=` and can end up in proxy logs. Treat it as a password and rotate it if needed.
16. **Picked staff name is not authenticated.** It is a label for the history, not proof of identity.
17. **`pypdf` is pinned.** The parsers were validated with that exact version. Re-run the validation after any upgrade.
18. **PDF files are outside the database.** A database restore without the `/srv/visionpark/data` folder loses the receipt PDFs.

### Cutover and cleanup checklist

These come from the deployment guide. Confirm each one is done:

- [ ] Logic App `VisionPark-ContainerDrop-AI` disabled, then deleted
- [ ] Power Automate flows STEP1 and STEP2 and the CSV archive flow switched off
- [ ] Scheduled `container_drop_pdf_to_json.py` on SCPC0523TAMHAR removed
- [ ] `sync_containers.py` and its Access database retired
- [ ] SharePoint lists set read-only, later archived
- [ ] OpenAI API key in `container_drop_to_json/.env` revoked
- [ ] Client secret in `container_emptying_archiving/config.json` rotated
- [ ] `INTAKE_MODE=live` and `EMAIL_MODE=live` in production

---

## 11 Reference

### API overview

The full interactive list is at `/api/docs` on the server.

| Area | Endpoints | Role |
|---|---|---|
| Start-up | `GET /api/auth-config`, `/api/me`, `/api/config`, `/api/state`, `/api/events` (live) | public / signed in |
| Driver | `POST /api/containers/{id}/drive-to-gate`, `placed-at-gate`, `picked-from-gate`, `dropped-for-return`, `not-fully-loaded-photo` | driver |
| Gate | `POST /api/containers/{id}/start-emptying`, `pause-emptying`, `resume-emptying`, `finish-emptying` | gate |
| Management | `POST /api/containers` (add), `PATCH /api/containers/{id}` (edit), `request-transfer`, `requested-gate`, `GET /api/containers` (search), `GET /api/containers/{id}/events` (history) | management |
| Gates | `POST /api/gates/{id}/block`, `unblock`, `fix` (management). `GET /api/gates/all`, `POST /api/gates`, `PUT /api/gates/{id}` (admin) | management / admin |
| Intake | `GET /api/intake/documents`, `.../{id}/pdf`, `POST .../{id}/resolve`, `.../{id}/dismiss`, `POST /api/intake/upload`, `GET /api/intake/messages` | management |
| Intake admin | `POST /api/intake/messages/{id}/retry`, `POST /api/intake/run` | admin |
| Admin | `GET /api/settings`, `PUT /api/settings/{key}`, `/api/staff` | admin |
| System | `GET /api/health` (management), `POST /api/test-email` (admin), `GET /healthz` (Docker) | |
| Export | `GET /api/export/containers.csv` | management or key |

### Web app pages

| Address | Page | Role |
|---|---|---|
| `#/` | Home | signed in |
| `#/driver`, `#/driver/<id>` | Driver list and detail | driver |
| `#/gate`, `#/gate/<gate>` | Gate selection and gate screen | gate |
| `#/management` | Overview, add, edit, transfers, gates | management |
| `#/review` | Intake: needs review, recent documents and messages, upload | management |
| `#/kiosk` | Wall board | kiosk |
| `#/system` | System status | management |
| `#/admin` | Settings, staff, gates | admin |

### Glossary

| Term | Meaning |
|---|---|
| PO / order number / Title | Schou purchase order, `PODK` + 7 digits. Called "Title" in the old SharePoint list and in the API |
| Container number | 4 letters + 7 digits (ISO 6346), for example `MSKU1234567` |
| Forwarder | Transport company that drops the container (Ancotrans, Fredericia Shipping, …) |
| Transportkvittering | The forwarder's transport receipt PDF that starts the flow |
| Customer drop / external order | A container on a receipt that was delivered to someone other than Schou |
| Shadow mode | Intake runs read-only next to the old system for comparison |
| Device account | A Keycloak user for a shared tablet or the kiosk |
| SSE | Server-Sent Events, the live push from server to screens |
| Advisory lock | A Postgres lock the intake takes so only one app copy processes the mailbox |
