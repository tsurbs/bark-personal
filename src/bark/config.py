"""Application configuration — all env vars live here."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram
    telegram_bot_token: str | None = Field(default=None, alias="TELEGRAM_BOT_TOKEN")
    telegram_enabled: bool = Field(default=True, alias="TELEGRAM_ENABLED")
    owner_telegram_id: int = Field(default=0, alias="OWNER_TELEGRAM_ID")
    allowed_telegram_ids: Annotated[list[int], NoDecode] = Field(
        default_factory=list,
        alias="ALLOWED_TELEGRAM_IDS",
    )
    owner_name: str = Field(default="Owner", alias="OWNER_NAME")
    thread_badge_enabled: bool = Field(default=True, alias="THREAD_BADGE_ENABLED")

    # LLM (OpenRouter)
    openrouter_api_key: str = Field(alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = Field(
        default="https://openrouter.ai/api/v1",
        alias="OPENROUTER_BASE_URL",
    )
    primary_model: str = Field(
        default="anthropic/claude-sonnet-4",
        alias="PRIMARY_MODEL",
    )
    fast_model: str = Field(
        default="google/gemini-2.5-flash",
        alias="FAST_MODEL",
    )
    thread_naming_model: str = Field(
        default="google/gemini-2.5-flash-lite",
        alias="THREAD_NAMING_MODEL",
    )
    thread_naming_enabled: bool = Field(default=True, alias="THREAD_NAMING_ENABLED")
    stt_model: str = Field(
        default="openai/whisper-1",
        alias="STT_MODEL",
    )
    image_model: str = Field(
        default="google/gemini-2.5-flash-image",
        alias="IMAGE_MODEL",
    )
    # Research subagents (Cursor Composer-style models are Cursor-only;
    # point this at any fast agentic OpenRouter model instead)
    subagent_model: str = Field(
        default="google/gemini-2.5-flash",
        alias="SUBAGENT_MODEL",
    )
    subagent_request_limit: int = Field(default=12, alias="SUBAGENT_REQUEST_LIMIT")
    subagent_max_parallel: int = Field(default=4, alias="SUBAGENT_MAX_PARALLEL")
    subagent_max_briefs: int = Field(default=6, alias="SUBAGENT_MAX_BRIEFS")
    # Main agent LLM round-trips per user message (None = unlimited)
    agent_request_limit: int | None = Field(default=None, alias="AGENT_REQUEST_LIMIT")

    # Database
    database_url: str = Field(alias="DATABASE_URL")

    # Memory
    history_token_budget: int = Field(default=24_000, alias="HISTORY_TOKEN_BUDGET")
    memory_top_k: int = Field(default=5, alias="MEMORY_TOP_K")
    conversation_recall_limit: int = Field(default=8, alias="CONVERSATION_RECALL_LIMIT")
    session_idle_minutes: int = Field(default=120, alias="SESSION_IDLE_MINUTES")
    embedding_model: str = Field(
        default="openai/text-embedding-3-small",
        alias="EMBEDDING_MODEL",
    )
    topic_shift_enabled: bool = Field(default=True, alias="TOPIC_SHIFT_ENABLED")
    topic_shift_similarity_threshold: float = Field(
        default=0.35,
        alias="TOPIC_SHIFT_SIMILARITY_THRESHOLD",
    )
    topic_shift_min_thread_messages: int = Field(
        default=4,
        alias="TOPIC_SHIFT_MIN_THREAD_MESSAGES",
    )
    topic_shift_recent_user_messages: int = Field(
        default=5,
        alias="TOPIC_SHIFT_RECENT_USER_MESSAGES",
    )

    # Optional integrations
    firecrawl_api_key: str | None = Field(default=None, alias="FIRECRAWL_API_KEY")
    notion_api_key: str | None = Field(default=None, alias="NOTION_API_KEY")
    github_token: str | None = Field(default=None, alias="GITHUB_TOKEN")
    google_credentials_path: str | None = Field(
        default=None,
        alias="GOOGLE_CREDENTIALS_PATH",
    )
    google_client_secrets_path: str | None = Field(
        default=None,
        alias="GOOGLE_CLIENT_SECRETS_PATH",
    )
    google_client_id: str | None = Field(default=None, alias="GOOGLE_CLIENT_ID")
    google_client_secret: str | None = Field(default=None, alias="GOOGLE_CLIENT_SECRET")
    google_refresh_token: str | None = Field(default=None, alias="GOOGLE_REFRESH_TOKEN")

    # Browser (self-hosted browserless over CDP)
    browser_cdp_url: str | None = Field(default=None, alias="BROWSER_CDP_URL")
    browser_idle_timeout_seconds: int = Field(
        default=300,
        alias="BROWSER_IDLE_TIMEOUT_SECONDS",
    )

    # S3 (optional artifact storage)
    s3_endpoint_url: str | None = Field(default=None, alias="S3_ENDPOINT_URL")
    s3_access_key_id: str | None = Field(default=None, alias="S3_ACCESS_KEY_ID")
    s3_secret_access_key: str | None = Field(default=None, alias="S3_SECRET_ACCESS_KEY")
    s3_bucket_name: str | None = Field(default=None, alias="S3_BUCKET_NAME")
    s3_public_url_base: str | None = Field(default=None, alias="S3_PUBLIC_URL_BASE")

    # Shell sandbox
    workspace_dir: Path = Field(default=Path("workspace"), alias="WORKSPACE_DIR")

    # Coding mode (opencode PTY sessions in web stage)
    coding_opencode_command: str = Field(default="opencode", alias="CODING_OPENCODE_COMMAND")
    coding_idle_minutes: int = Field(default=30, alias="CODING_IDLE_MINUTES")
    coding_scrollback_bytes: int = Field(default=262_144, alias="CODING_SCROLLBACK_BYTES")
    coding_mount_roots: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        alias="CODING_MOUNT_ROOTS",
    )

    # Scheduler
    digest_cron: str | None = Field(default=None, alias="DIGEST_CRON")

    # MCP servers (JSON file path)
    mcp_config_path: Path | None = Field(default=None, alias="MCP_CONFIG_PATH")

    # Observability
    logfire_token: str | None = Field(default=None, alias="LOGFIRE_TOKEN")
    debug_timing: bool = Field(default=True, alias="BARK_DEBUG")

    # Web surface (FastAPI + WebSocket PWA backend)
    web_enabled: bool = Field(default=False, alias="WEB_ENABLED")
    web_host: str = Field(default="0.0.0.0", alias="WEB_HOST")
    web_port: int = Field(default=8080, alias="WEB_PORT")
    web_session_secret: str = Field(default="", alias="WEB_SESSION_SECRET")
    web_rotation_policy: str = Field(default="suggest", alias="WEB_ROTATION_POLICY")
    web_pairing_code: str = Field(default="", alias="WEB_PAIRING_CODE")
    web_push_vapid_public_key: str = Field(default="", alias="WEB_PUSH_VAPID_PUBLIC_KEY")
    web_push_vapid_private_key: str = Field(default="", alias="WEB_PUSH_VAPID_PRIVATE_KEY")
    web_push_vapid_claims_email: str = Field(
        default="mailto:owner@example.com",
        alias="WEB_PUSH_VAPID_CLAIMS_EMAIL",
    )
    web_assetlinks_package: str = Field(default="", alias="WEB_ASSETLINKS_PACKAGE")
    web_assetlinks_fingerprint: str = Field(default="", alias="WEB_ASSETLINKS_FINGERPRINT")
    web_static_dir: Path | None = Field(default=None, alias="WEB_STATIC_DIR")
    web_secure_cookies: bool = Field(default=False, alias="WEB_SECURE_COOKIES")

    @model_validator(mode="after")
    def validate_surface_config(self) -> "Settings":
        if self.web_enabled and not self.web_session_secret.strip():
            raise ValueError("WEB_SESSION_SECRET is required when WEB_ENABLED=true")
        if self.web_enabled and not self.web_pairing_code.strip():
            raise ValueError("WEB_PAIRING_CODE is required when WEB_ENABLED=true")
        if self.telegram_enabled and not self.telegram_bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN is required when TELEGRAM_ENABLED=true")
        if not self.web_enabled and not self.telegram_enabled:
            raise ValueError("At least one of WEB_ENABLED or TELEGRAM_ENABLED must be true")
        return self

    @field_validator("web_rotation_policy")
    @classmethod
    def validate_rotation_policy(cls, value: str) -> str:
        allowed = {"auto", "idle_only", "manual", "suggest"}
        if value not in allowed:
            raise ValueError(f"WEB_ROTATION_POLICY must be one of: {', '.join(sorted(allowed))}")
        return value

    @field_validator("mcp_config_path", mode="before")
    @classmethod
    def empty_mcp_path_to_none(cls, value: object) -> Path | None:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("agent_request_limit", mode="before")
    @classmethod
    def parse_agent_request_limit(cls, value: object) -> int | None:
        if value is None or value == "":
            return None
        if isinstance(value, str) and value.strip().lower() in {"none", "unlimited", "0"}:
            return None
        return int(value)

    @field_validator("allowed_telegram_ids", mode="before")
    @classmethod
    def parse_allowed_ids(cls, value: object) -> list[int]:
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return [int(v) for v in value]
        if isinstance(value, int):
            return [value]
        return [int(part.strip()) for part in str(value).split(",") if part.strip()]

    @field_validator("coding_mount_roots", mode="before")
    @classmethod
    def parse_coding_mount_roots(cls, value: object) -> list[str]:
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        return [part.strip() for part in str(value).split(",") if part.strip()]

    @property
    def files_dir(self) -> Path:
        """Persistent directory for agent-created and user-uploaded files."""
        return self.workspace_dir / "files"

    @property
    def projects_dir(self) -> Path:
        """Global coding projects tree (per-chat subfolders created on demand)."""
        return self.workspace_dir / "projects"

    @property
    def all_allowed_telegram_ids(self) -> set[int]:
        ids = {self.owner_telegram_id, *self.allowed_telegram_ids}
        return ids

    def is_user_allowed(self, telegram_user_id: int) -> bool:
        return telegram_user_id in self.all_allowed_telegram_ids


@lru_cache
def get_settings() -> Settings:
    return Settings()
