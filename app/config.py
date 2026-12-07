"""All settings come from environment variables (or a .env file next to the app).

Nothing here is secret by default; secrets are only ever read from the environment.
See .env.example for every variable with a short explanation.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ---- Database (our Postgres server) ----
    # e.g. postgresql+psycopg://visionpark:secret@db.schou.local:5432/apps
    database_url: str = "sqlite:///./visionpark-dev.db"
    # Every table/view lives in this schema; the app sets search_path to it on connect.
    db_schema: str = "visionpark"

    # ---- Files ----
    data_dir: str = "./data"  # PDF archive + uploaded photos (bind-mounted volume in Docker)

    # ---- Auth (Keycloak, OIDC) ----
    # Issuer = https://<keycloak-host>/realms/<realm>
    keycloak_issuer: str = ""
    # Public client used by the browser app (PKCE). Its client roles are the app roles.
    keycloak_client_id: str = "visionpark-web"
    # Accepted "aud"/"azp" values. Defaults to the client id.
    keycloak_audience: str = ""
    # Scopes the browser asks for. Add "offline_access" if device accounts should get offline tokens.
    keycloak_scope: str = "openid profile email"
    # Only for local development: every request is treated as an admin user. Never enable in production.
    auth_disabled: bool = False

    # ---- Microsoft 365 (Graph, app-only) for the shipping@ mailbox and outgoing mail ----
    graph_tenant_id: str = ""
    graph_client_id: str = ""
    graph_client_secret: str = ""
    intake_mailbox: str = "shipping@schou.com"
    mail_sender: str = "shipping@schou.com"  # mailbox the app sends notifications from

    # ---- Intake (replaces the Logic App) ----
    # off: do nothing | shadow: read mail + parse + store results, never touch the mailbox
    # or create containers | live: full processing
    intake_mode: Literal["off", "shadow", "live"] = "shadow"
    intake_interval_seconds: int = 60
    intake_senders: str = "mail_agent@picit.dk,NoReply@ancotrans.dk"
    intake_subject_contains: str = "Transportkvittering"
    intake_archive_folder: str = "VP Empty container reports"
    # Shadow mode also scans the archive folder, because the Logic App moves mails out of the inbox.
    intake_lookback_hours: int = 72

    # ---- Optional LLM fallback for PDFs the template parsers can't read ----
    # Any OpenAI-compatible chat completions endpoint (OpenAI, Ollama, vLLM, Azure OpenAI v1, ...).
    llm_base_url: str = ""  # e.g. http://ollama:11434/v1  or  https://api.openai.com/v1
    llm_api_key: str = ""
    llm_model: str = ""

    # ---- Email notifications ----
    # live: real recipients | redirect: everything to email_redirect_to, marked [TEST] | off: nothing
    email_mode: Literal["live", "redirect", "off"] = "redirect"
    email_redirect_to: str = "tamhar@schou.com"

    # ---- Misc ----
    export_api_key: str = ""  # enables /api/export/*.csv with ?key=... for Excel "From Web"
    timezone: str = "Europe/Copenhagen"
    documentation_url: str = ""
    log_level: str = "INFO"

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def senders(self) -> list[str]:
        return [s.strip().lower() for s in self.intake_senders.split(",") if s.strip()]

    @property
    def audiences(self) -> list[str]:
        raw = self.keycloak_audience or self.keycloak_client_id
        return [a.strip() for a in raw.split(",") if a.strip()]

    @property
    def graph_configured(self) -> bool:
        return bool(self.graph_tenant_id and self.graph_client_id and self.graph_client_secret)

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()
