"""Shared fixtures for Task 1 Phase 1 tests."""

from __future__ import annotations

from pathlib import Path
import pytest

from app.config import Settings
from app.db.database import init_db
from app.db.vector_store import DeterministicHashEmbedder, HybridVectorStore


@pytest.fixture
async def test_settings(tmp_path: Path) -> Settings:
    """Create isolated temp settings in offline mock mode."""
    settings = Settings(
        db_path=tmp_path / "test_kb.db",
        images_dir=tmp_path / "images",
        crawl_delay_seconds=0.0,
        crawl_max_concurrency=2,
        crawl_batch_size=2,
        offline_mock_mode=True,
        daily_sync_enabled=False,
        kb_sitemap_url="https://support.example.com/support/sitemap.xml",
    )
    await init_db(settings.db_path)
    return settings


@pytest.fixture
def vector_store() -> HybridVectorStore:
    """Deterministic zero-network vector store for unit tests."""
    return HybridVectorStore(DeterministicHashEmbedder())
