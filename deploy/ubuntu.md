# Deploying on the Ubuntu server

The app is one Docker container (`visionpark`). It uses:

| Service | How it's used |
|---|---|
| Postgres | The existing server. The app has its own `visionpark` schema. |
| Keycloak | The existing server. Handles sign-in. |
| Microsoft 365 | Only for the shipping@ mailbox and outgoing mail, through Graph. |
| Reverse proxy | Whatever already terminates TLS on the server (nginx or Traefik). |

## 1. Postgres (DBA, once)

```bash
psql -h <db-host> -U postgres -d <database> \
  -v app_password="'<strong password>'" -v reporting_password="'<strong password>'" \
  -f deploy/sql/setup.sql
```

The app creates and upgrades its own tables and views on every start (`alembic upgrade head`).
Back up the `visionpark` schema with your normal Postgres backups (`pg_dump -n visionpark`).

## 2. Keycloak (once)

Do these steps in the realm the app uses (for example `schou`).

1. **Clients → Create client**
   - Client ID: `visionpark-web`
   - Client type: OpenID Connect
   - Client authentication: **off** (public client)
   - Standard flow: **on**; Direct access grants: off
   - Valid redirect URIs: `https://visionpark.schou.local/*`
   - Valid post logout redirect URIs: `https://visionpark.schou.local/*`
   - Web origins: `https://visionpark.schou.local`
   - Advanced → Proof Key for Code Exchange Code Challenge Method: **S256**
2. **Client → Roles.** Create `driver`, `gate`, `kiosk`, `management` and `admin`.
   - `admin` implies every role.
   - `management` implies driver + gate + kiosk.
   - The app expands these itself, so you only assign the "highest" role.
3. **Mappers.** Make sure the access token contains `resource_access.visionpark-web.roles`. This is the default "client roles" mapper in the `roles` scope.
4. **Office users.** Assign roles to people, or to groups such as `visionpark-management`. If the realm is federated with Entra ID, people simply use their Microsoft login.
5. **Shared tablets and the kiosk screen.** Create one user per device and give it exactly one role:

   | User | Role |
   |---|---|
   | `vp-truck-01` | driver |
   | `vp-gate-17` | gate |
   | `vp-kiosk-01` | kiosk |

   Staff pick their own name in the app ("Working: …"). That name is stored with every action. Manage the list under Admin → Staff names.
6. **Long sessions for devices.** A tablet should not ask for a password every morning. Choose one:
   - **Realm settings → Sessions:** SSO Session Idle / Max (e.g. 30 days) and the matching Client Session settings on `visionpark-web`.
   - **Offline tokens:** give the device users the `offline_access` role and set `KEYCLOAK_SCOPE=openid profile email offline_access`.

## 3. Microsoft 365 / Entra (once, M365 admin)

This only reads the shipping mailbox and sends notification mails. **No Azure resources are needed.**

1. **Entra ID → App registrations → New.** Name it "Vision Park mail". Single tenant, no redirect URI.
2. **API permissions → Microsoft Graph → Application permissions.** Add `Mail.ReadWrite` and `Mail.Send`, then **Grant admin consent**.
3. **Certificates & secrets.** Create a client secret and put it in `.env` (`GRAPH_CLIENT_SECRET`). Note the expiry date.
4. **Restrict the app to the two mailboxes** (Exchange Online PowerShell):

   ```powershell
   New-DistributionGroup -Name "VisionPark-App-Mailboxes" -Type Security -Members shipping@schou.com
   New-ApplicationAccessPolicy -AppId <client-id> -PolicyScopeGroupId VisionPark-App-Mailboxes `
     -AccessRight RestrictAccess -Description "Vision Park app: shipping mailbox only"
   Test-ApplicationAccessPolicy -AppId <client-id> -Identity shipping@schou.com   # -> Granted
   ```

   Add `MAIL_SENDER` to the group if it is a different mailbox.
5. **Legacy import only.** The import reads the SharePoint lists once and needs `Sites.Read.All`. The existing app from `container_emptying_archiving` already has it. Pass its values as `SP_TENANT_ID`, `SP_CLIENT_ID` and `SP_CLIENT_SECRET` when you run the import. You don't need it afterwards.

## 4. Install / update the app

```bash
sudo mkdir -p /srv/visionpark/data && sudo chown 10001 /srv/visionpark/data   # container runs as uid 10001
git clone <repo> /opt/visionpark && cd /opt/visionpark
cp .env.example .env && nano .env                                              # fill in, chmod 600 .env
docker compose up -d --build
docker compose logs -f app                                                     # "intake scheduled ..." etc.
curl -s http://127.0.0.1:8000/healthz                                          # {"ok":true}
```

To update: `git pull && docker compose up -d --build`. Migrations run automatically.

**Reverse proxy (nginx example).** Live updates use Server-Sent Events, so buffering must be off:

```nginx
server {
    listen 443 ssl;
    server_name visionpark.schou.local;
    # ssl_certificate ...; ssl_certificate_key ...;
    client_max_body_size 20m;                 # photo + PDF uploads
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_buffering off;                  # SSE
        proxy_read_timeout 1h;                # SSE
    }
}
```

The app must be served over **HTTPS**. Browsers only allow the sign-in crypto (`crypto.subtle`) and the camera on secure origins.

## 5. Import the SharePoint history

Run these inside the container, with the folders mounted read-only.

1. Copy the two folders onto the server, for example to `/srv/visionpark/import/`:
   - `delivered_containers/sharepoint_containerlist_archive`
   - `delivered_containers/processed`
2. Do a dry run first:

   ```bash
   docker compose run --rm -v /srv/visionpark/import:/import:ro \
     -e SP_TENANT_ID=... -e SP_CLIENT_ID=... -e SP_CLIENT_SECRET=... app \
     python -m scripts.import_legacy --csv-dir /import/sharepoint_containerlist_archive \
       --sharepoint --pdf-dir /import/processed --copy-pdfs --dry-run
   ```

3. Run it again without `--dry-run`.
4. Check that the container count equals the live list + the archive list + the CSV rows (5,775 archived on 2026-12-02), minus overlaps.

The import can be re-run. It never overwrites containers that the new app created itself.

## 6. Shadow week, then cutover

1. **Shadow week.** Set `INTAKE_MODE=shadow` and `EMAIL_MODE=redirect`, then `docker compose up -d`.
   - The app reads the mailbox (Inbox plus the archive folder) and parses every receipt. It records what it *would* do but changes nothing.
   - Compare Intake → Recent documents with the items the Logic App created in SharePoint.
2. **Cutover day, in this order:**
   1. Disable the Logic App `VisionPark-ContainerDrop-AI` (Azure portal → Disable).
   2. Run the import once more (step 5) to get the final SharePoint state.
   3. Set `INTAKE_MODE=live` and `EMAIL_MODE=live`, then `docker compose up -d`.
   4. Point the tablets and the kiosk at `https://visionpark.schou.local` (Chrome → "Add to home screen").
   5. Make the SharePoint lists read-only for a few weeks, then archive them.
3. **Afterwards, retire the old pieces:**
   - Power Automate flows STEP1 and STEP2.
   - The flow that writes `sharepoint_containerlist_archive` CSVs.
   - The scheduled `container_drop_pdf_to_json.py` on SCPC0523TAMHAR.
   - `sync_containers.py` and its Access database. Reports read the Postgres views instead.
   - The Logic App, the Power App, and the Azure OpenAI deployment if nothing else uses it.
4. **Security cleanup:**
   - Revoke the OpenAI API key in `container_drop_to_json/.env`.
   - Rotate the client secret in `container_emptying_archiving/config.json`. It is in plain text in a synced folder.

## 7. Excel / Power BI

Connect with the **PostgreSQL** connector as `visionpark_reporting`, to database `<database>`, schema `visionpark`.

| View | Contents |
|---|---|
| `v_containers` | One row per container. All timestamps, plus hours waiting for a gate, emptying hours (pause excluded), hours waiting for pickup and turnaround. |
| `v_container_events` | Every action: who, when, from which device or person. |
| `v_gate_daily` | Containers emptied per gate per day. |

- Power BI Service needs the on-premises data gateway for scheduled refresh.
- If a direct DB connection isn't possible, set `EXPORT_API_KEY` and use Excel → Data → From Web:
  `https://visionpark.schou.local/api/export/containers.csv?key=<key>&from=2026-01-01`
