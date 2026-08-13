"""Application configuration, loaded from environment / .env file."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Core ---
    app_name: str = "Foresight Simulation Platform"
    environment: Literal["development", "production", "test"] = "development"
    database_url: str = "sqlite:///./whatif.db"

    # Comma-separated list of allowed browser origins.
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- Simulation ---
    max_runs: int = Field(default=10_000, ge=100, le=200_000)
    default_runs: int = Field(default=2_000, ge=100, le=200_000)
    quick_runs: int = Field(default=1_000, ge=100, le=50_000)
    sim_workers: int = Field(default=4, ge=1, le=32)
    sim_chunk_size: int = Field(default=1024, ge=32, le=8192)
    max_duration_days: int = Field(default=730, ge=30, le=3650)

    # --- Limits / security ---
    max_body_bytes: int = Field(default=1_048_576, ge=1024)  # 1 MB
    max_upload_bytes: int = Field(default=5_242_880, ge=1024)  # 5 MB
    max_csv_rows: int = Field(default=5_000, ge=1, le=100_000)
    ai_rate_limit_per_minute: int = Field(default=20, ge=1, le=1000)

    # --- LLM (entirely optional; the product works without it) ---
    llm_provider: Literal["none", "openai_compatible"] = "none"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    # Some providers (e.g. Inception Mercury) require temperature in [0.5, 1.0].
    llm_temperature: float = Field(default=0.75, ge=0.0, le=1.5)
    llm_timeout_seconds: float = Field(default=45.0, gt=0, le=300)

    @field_validator("llm_provider", mode="before")
    @classmethod
    def _normalise_provider(cls, v: object) -> object:
        if isinstance(v, str) and v.strip() == "":
            return "none"
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def llm_enabled(self) -> bool:
        """True only when a provider is selected AND a key is actually present."""
        return self.llm_provider != "none" and bool(self.llm_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
