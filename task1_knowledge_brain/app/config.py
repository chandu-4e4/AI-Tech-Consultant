"""Configuration management for Task 1: The Knowledge Brain."""

from __future__ import annotations

from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


TASK_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = TASK_ROOT.parent


class Settings(BaseSettings):
    """Typed application settings loaded from root or local .env."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(TASK_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str = ""
    claude_fast_model: str = "claude-haiku-4-5"
    claude_balanced_model: str = "claude-sonnet-4-5"

    embedding_provider: str = "local"
    kb_sitemap_url: str = "https://support.brilliantdirectories.com/support/sitemap.xml"
    crawl_delay_seconds: float = Field(default=0.5, ge=0.0)
    crawl_max_concurrency: int = Field(default=2, ge=1, le=8)
    crawl_batch_size: int = Field(default=10, ge=1, le=100)
    crawl_timeout_seconds: float = Field(default=20.0, ge=1.0)
    crawl_user_agent: str = "AITechConsultantBot/1.0 (+polite-helpcenter-sync)"

    db_path: Path = TASK_ROOT / "data" / "knowledge_brain.db"
    images_dir: Path = TASK_ROOT / "data" / "images"

    usd_to_inr: float = 85.0
    offline_mock_mode: bool = False
    daily_sync_enabled: bool = True


def get_settings() -> Settings:
    """Create a Settings instance reflecting current environment."""
    return Settings()
