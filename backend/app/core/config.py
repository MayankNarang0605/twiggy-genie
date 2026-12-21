from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]  # backend/
REPO_ROOT = BASE_DIR.parent  # E:\TWIGGY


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

    # Database (Postgres in prod; SQLite fallback for fast local dev)
    database_url: str = f"sqlite:///{(BASE_DIR / 'twiggy_dev.db').as_posix()}"

    # Security & Tokens
    secret_key: str = "dev-only-change-me-in-production"
    bcrypt_rounds: int = 12
    auth_token_ttl_hours: int = 24
    eval_token_ttl_hours: int = 24
    confirmation_ttl_minutes: int = 10

    # Commerce & Simulator
    delivery_base_dispatch_minutes: int = 5
    delivery_minutes_per_km: float = 3.0
    delivery_fee_flat_inr: int = 20
    delivery_free_above_inr: int = 499
    platform_fee_inr: int = 0
    gst_rate: float = 0.05
    high_value_order_threshold_inr: int = 2000
    simulator_enabled: bool = True
    simulator_step_seconds: int = 20

    # MCP
    mcp_server_path: str = "/mcp"
    mcp_public_url: str = "http://localhost:8000/mcp"

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
