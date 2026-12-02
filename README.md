# Vision Park container platform

One app for the whole Vision Park container flow. It replaces the SharePoint lists, the Logic App, the Power Automate flows, the Power App and the local scripts. Its data lives in our own Postgres.

```
forwarder mail ──► intake (every minute) ──► Postgres ◄── web app (driver · gate · management · kiosk)
 shipping@          PDF → template parser        │                │
                    → LLM fallback (optional)     │                └─► notification mails (Graph)
                    → manual review queue         └─► reporting views ─► Excel / Power BI
```

| What | Where |
|---|---|
| API, workflow rules (status changes, gates, mails) | `app/services/workflow.py` |
| Mail intake (replaces Logic App) | `app/services/intake.py`, `app/services/graph_mail.py` |
| Receipt parsers (Ancotrans, Fredericia, LLM fallback) | `app/parsers/` |
| Tables / migrations / reporting views | `app/models.py`, `migrations/versions/` |
| Sign-in (Keycloak) | `app/auth.py`, `web/js/auth.js` |
| Browser app (Preact, no build step) | `web/` |
| Import of the SharePoint history | `scripts/import_legacy.py` |
| Deployment, Keycloak, M365, cutover | `deploy/ubuntu.md` |

## How it works

- **Intake.** Every minute the app reads new "Transportkvittering" mails in shipping@ through Microsoft Graph (app-only). It stores each PDF under `DATA_DIR/pdf/` and parses it.
  - The template parsers read **5,807 of the 5,817** archived receipts completely (99.8%) with no AI. Order and container numbers match the SharePoint history wherever it exists; the few differences found were typos in the history.
  - The other 10 go to **Intake → Needs review**, where someone opens the PDF and confirms the values:
    - 8 receipts whose booking reference names a different container than the container field;
    - 2 receipts without a PO number.
  - **Management → Edit** corrects data afterwards (notes, typos, times). Every correction is logged. This replaces editing the SharePoint list by hand.
  - Customer drops (not delivered to Schou) are kept in `external_orders`.
  - `INTAKE_MODE=shadow` runs the whole thing read-only, side by side with the Logic App.
- **Tracking.** The same screens as the old web app:
  - Every action is one database transaction: status check, container, gate and history row.
  - Emails are sent afterwards. A failed mail never undoes the action.
  - Devices get changes pushed live (Server-Sent Events) instead of polling every 15 seconds.
- **History.** `container_events` records every action, with the device account and the person picked on the tablet. "Archiving" is just a status. There are no daily CSV copies or second lists any more.
- **Roles (Keycloak client roles):**

  | Role | Access |
  |---|---|
  | `driver` | Driver screens |
  | `gate` | Gate screens |
  | `kiosk` | The kiosk board |
  | `management` | Everything above, plus intake review and system status |
  | `admin` | Everything, plus settings, staff and gates |

## Development

```bash
python -m venv .venv && .venv/Scripts/activate        # or source .venv/bin/activate
pip install -r requirements-dev.txt
pytest                                                # workflow + parser tests (SQLite, no services needed)

# run locally without Keycloak / Postgres / M365:
set AUTH_DISABLED=true & set EMAIL_MODE=off           # (bash: export ...)
alembic upgrade head && python -m scripts.seed_demo
uvicorn app.main:app --reload                         # http://127.0.0.1:8000
```

To check the parsers against the real archive:

```bash
python -m scripts.validate_parsers --pdfs ".../delivered_containers/processed" --csv ".../sharepoint_containerlist_archive"
```

`pypdf` is pinned in `requirements.txt` because the parsers were validated with that exact version. After upgrading it, re-run the validation.

## Production

Docker on the Ubuntu server, with the existing Postgres and Keycloak. See [deploy/ubuntu.md](deploy/ubuntu.md).
