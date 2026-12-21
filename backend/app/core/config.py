from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]  # backend/
REPO_ROOT = BASE_DIR.parent  # E:\TWIGGY

_DEV_FALLBACK_SECRET = "dev-only-change-me-in-production-twiggy-genie-2026"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BASE_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "Twiggy Genie API"
    app_env: str = "development"
    log_level: str = "INFO"
    allowed_origins: str = "http://localhost:3000"

    # Database (PostgreSQL in prod; SQLite fallback for fast local dev)
    database_url: str = f"sqlite:///{(BASE_DIR / 'twiggy_dev.db').as_posix()}"

    # Security & JWT
    secret_key: str = _DEV_FALLBACK_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440
    bcrypt_rounds: int = 12
    confirmation_ttl_minutes: int = 5

    # Commerce & Simulator (Day 2)
    delivery_base_dispatch_minutes: int = 5
    delivery_minutes_per_km: float = 3.0
    delivery_fee_flat_inr: int = 20
    delivery_free_above_inr: int = 499
    platform_fee_inr: int = 0
    gst_rate: float = 0.05
    high_value_order_threshold_inr: int = 2000
    simulator_enabled: bool = True
    simulator_step_seconds: int = 20

    # MCP (Day 2)
    mcp_server_path: str = "/mcp"
    mcp_public_url: str = "http://localhost:8000/mcp"
    mcp_internal_url: str = "http://127.0.0.1:8000/mcp"

    # LLM & Genie Agent (Day 3)
    llm_provider: str = "gemini"  # gemini | groq | openrouter | openai
    llm_model: str = "gemini-3.5-flash-lite"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_timeout_seconds: float = 45.0
    llm_input_cost_per_1m_usd: float = 0.15
    llm_output_cost_per_1m_usd: float = 0.60
    agent_max_tool_iterations: int = 8
    agent_max_history_messages: int = 20

    @property
    def resolved_llm_base_url(self) -> str:
        if self.llm_base_url.strip():
            return self.llm_base_url.strip().rstrip("/")
        provider_defaults = {
            "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
            "groq": "https://api.groq.com/openai/v1",
            "openrouter": "https://openrouter.ai/api/v1",
            "openai": "https://api.openai.com/v1",
        }
        return provider_defaults.get(
            self.llm_provider.strip().lower(),
            "https://generativelanguage.googleapis.com/v1beta/openai",
        )

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, v: str) -> str:
        url = (v or "").strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @field_validator("jwt_algorithm")
    @classmethod
    def _validate_jwt_algorithm(cls, v: str) -> str:
        allowed = {"HS256", "HS384", "HS512"}
        alg = (v or "").strip().upper()
        if alg not in allowed:
            raise ValueError(f"Unsupported JWT_ALGORITHM '{v}'. Must be one of {sorted(allowed)}.")
        return alg

    @field_validator("access_token_expire_minutes")
    @classmethod
    def _validate_ttl(cls, v: int) -> int:
        if v < 1 or v > 43200:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be between 1 and 43200.")
        return v

    def validate_for_startup(self) -> None:
        if not self.database_url.strip():
            raise ValueError("DATABASE_URL must be configured.")
        if self.app_env.lower() == "production":
            if self.secret_key == _DEV_FALLBACK_SECRET or len(self.secret_key) < 32:
                raise ValueError(
                    "In production, SECRET_KEY must be set to a random string >= 32 characters."
                )

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_for_startup()
    return settings
