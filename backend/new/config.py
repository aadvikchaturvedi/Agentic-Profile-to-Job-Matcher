from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional
from pydantic import Field


class Settings(BaseSettings):
    # Keep DB path stable regardless of current working directory.
    # Default to a file inside backend/new/ (which exists in-repo).
    database_url: str = "sqlite:///./backend/new/job_extract.db"
    llm_base_url: str = Field(
        default="http://localhost:11434",
        validation_alias="JOBEXTRACT_LLM_BASE_URL",
    )
    llm_model: str = Field(
        default="mistral",
        validation_alias="JOBEXTRACT_LLM_MODEL",
    )
    llm_api_key: Optional[str] = None
    groq_api_key: Optional[str] = Field(
        default=None,
        validation_alias="GROQ_API_KEY"
    )
    llm_provider: str = "ollama"
    # Browser origins allowed to call the API: the extension, plus localhost in dev.
    # Development only: set to empty in production.
    frontend_url: str = Field(
        default="http://localhost:3000", validation_alias="FRONTEND_URL"
    )
    # Placeholder: set to chrome-extension://<extension-id> in Phase 4.
    extension_origin: str = Field(default="", validation_alias="EXTENSION_ORIGIN")
    max_retries: int = 2
    retry_base_delay: float = 1.0
    max_concurrent_runs: int = 2  # each run holds a Chromium
    max_active_runs: int = 20  # running, queued and paused, across everyone
    max_active_runs_per_owner: int = 3
    max_run_seconds: int = 1200  # includes time spent paused
    llm_timeout_seconds: float = 60.0  # a local model can need 30s just to load
    runs_per_hour: int = 10
    uploads_per_hour: int = 10
    # IDs are free to create, so each address is limited too.
    ip_multiplier: int = 4
    retention_days: int = 30
    privacy_contact: str = (
        "https://github.com/aadvikchaturvedi/Agentic-Profile-to-Job-Matcher/issues"
    )
    rate_limit_per_domain: int = 1
    playwright_headless: bool = True

    # Redis configuration
    redis_url: str = "redis://localhost:6379/0"
    redis_enabled: bool = False
    redis_queue_key: str = "pipeline:queue"
    redis_llm_token_key: str = "llm:tokens"
    llm_rate_per_minute: int = 30
    llm_burst_size: int = 10

    model_config = SettingsConfigDict(
        env_prefix="JOBEXTRACT_",
        env_file=".env",
        extra="ignore",
    )


    @property
    def allowed_origins(self) -> list[str]:
        origins = (self.frontend_url, self.extension_origin)
        return [o.strip().rstrip("/") for o in origins if o.strip()]


settings = Settings()
