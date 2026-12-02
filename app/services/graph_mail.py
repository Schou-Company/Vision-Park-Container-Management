"""Microsoft Graph, app-only (client credentials). Only mail is used:
reading/moving messages in the intake mailbox and sending notifications.

Entra app registration needs APPLICATION permissions Mail.ReadWrite + Mail.Send, restricted to the
intake/sender mailboxes with an Exchange Application Access Policy (see deploy/ubuntu.md).
"""
import base64
import logging
import time
from datetime import datetime
from urllib.parse import quote

import httpx
import msal

from ..config import Settings, get_settings

log = logging.getLogger(__name__)
GRAPH = "https://graph.microsoft.com/v1.0"


class GraphError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"Graph {status}: {message}")
        self.status = status


class GraphMail:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or get_settings()
        if not self.s.graph_configured:
            raise RuntimeError("Graph is not configured (GRAPH_TENANT_ID / GRAPH_CLIENT_ID / GRAPH_CLIENT_SECRET)")
        self._app = msal.ConfidentialClientApplication(
            client_id=self.s.graph_client_id,
            client_credential=self.s.graph_client_secret,
            authority=f"https://login.microsoftonline.com/{self.s.graph_tenant_id}",
        )
        self._http = httpx.Client(timeout=60)
        self._folder_cache: dict[tuple[str, str], str] = {}

    def _token(self) -> str:
        r = self._app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        if "access_token" not in r:
            raise GraphError(401, f"{r.get('error')}: {r.get('error_description')}")
        return r["access_token"]

    def request(self, method: str, path: str, *, params=None, json=None) -> dict | None:
        url = path if path.startswith("https://") else GRAPH + path
        for attempt in range(5):
            r = self._http.request(method, url, params=params, json=json, headers={"Authorization": f"Bearer {self._token()}"})
            if r.status_code in (429, 503, 504) and attempt < 4:
                time.sleep(float(r.headers.get("Retry-After") or 2**attempt))
                continue
            if r.status_code >= 400:
                try:
                    msg = r.json().get("error", {}).get("message", r.text)
                except ValueError:
                    msg = r.text
                raise GraphError(r.status_code, msg)
            return None if r.status_code in (202, 204) or not r.content else r.json()
        raise GraphError(503, "Graph kept throttling")

    # ---- reading ----
    def folder_id(self, mailbox: str, name: str) -> str:
        """Resolve a mail folder by display name (top level or one level under Inbox)."""
        key = (mailbox, name.lower())
        if key in self._folder_cache:
            return self._folder_cache[key]
        if name.lower() == "inbox":
            return "inbox"
        mb = quote(mailbox)
        flt = {"$filter": f"displayName eq '{name.replace(chr(39), chr(39) * 2)}'"}
        for base in (f"/users/{mb}/mailFolders", f"/users/{mb}/mailFolders/inbox/childFolders"):
            res = self.request("GET", base, params=flt)
            if res and res.get("value"):
                self._folder_cache[key] = res["value"][0]["id"]
                return self._folder_cache[key]
        raise GraphError(404, f"Mail folder '{name}' not found in {mailbox}")

    def list_messages(self, mailbox: str, folder: str, since: datetime) -> list[dict]:
        fid = self.folder_id(mailbox, folder)
        params = {
            "$filter": f"receivedDateTime ge {since.strftime('%Y-%m-%dT%H:%M:%SZ')} and hasAttachments eq true",
            "$select": "id,internetMessageId,subject,from,receivedDateTime,isRead",
            "$orderby": "receivedDateTime asc",
            "$top": "50",
        }
        url = f"/users/{quote(mailbox)}/mailFolders/{fid}/messages"
        out: list[dict] = []
        while url:
            res = self.request("GET", url, params=params) or {}
            out.extend(res.get("value", []))
            url, params = res.get("@odata.nextLink"), None
        return out

    def pdf_attachments(self, mailbox: str, message_id: str) -> list[tuple[str, bytes]]:
        res = self.request("GET", f"/users/{quote(mailbox)}/messages/{message_id}/attachments") or {}
        out = []
        for a in res.get("value", []):
            name = a.get("name") or "attachment.pdf"
            if a.get("@odata.type") == "#microsoft.graph.fileAttachment" and name.lower().endswith(".pdf"):
                out.append((name, base64.b64decode(a["contentBytes"])))
        return out

    # ---- changing ----
    def set_read(self, mailbox: str, message_id: str, read: bool) -> None:
        self.request("PATCH", f"/users/{quote(mailbox)}/messages/{message_id}", json={"isRead": read})

    def move(self, mailbox: str, message_id: str, folder: str) -> None:
        fid = self.folder_id(mailbox, folder)
        self.request("POST", f"/users/{quote(mailbox)}/messages/{message_id}/move", json={"destinationId": fid})

    def send_mail(self, sender: str, to: list[str], subject: str, html: str, bcc: list[str] | None = None,
                  attachments: list[tuple[str, str, bytes]] | None = None) -> None:
        rcpt = lambda xs: [{"emailAddress": {"address": a}} for a in xs]  # noqa: E731
        msg = {
            "subject": subject,
            "body": {"contentType": "HTML", "content": html},
            "toRecipients": rcpt(to),
            "bccRecipients": rcpt(bcc or []),
            "attachments": [
                {"@odata.type": "#microsoft.graph.fileAttachment", "name": n, "contentType": ct,
                 "contentBytes": base64.b64encode(b).decode()}
                for n, ct, b in (attachments or [])
            ],
        }
        self.request("POST", f"/users/{quote(sender)}/sendMail", json={"message": msg, "saveToSentItems": True})


_client: GraphMail | None = None


def graph_client() -> GraphMail:
    global _client
    if _client is None:
        _client = GraphMail()
    return _client
