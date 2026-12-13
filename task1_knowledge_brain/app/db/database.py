"""Async SQLite connection and schema migrations for Task 1."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import aiosqlite


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS crawl_jobs (
    id TEXT PRIMARY KEY,
    sitemap_url TEXT NOT NULL,
    job_type TEXT NOT NULL CHECK (job_type IN ('FULL_CRAWL', 'DAILY_SYNC')),
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'PAUSED', 'COMPLETED', 'FAILED')),
    total_urls INTEGER NOT NULL DEFAULT 0,
    processed_urls INTEGER NOT NULL DEFAULT 0,
    added_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    removed_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NULL
);

CREATE TABLE IF NOT EXISTS crawl_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES crawl_jobs(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    lastmod TEXT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'FETCHED', 'PROCESSED', 'FAILED')),
    retry_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(job_id, url)
);

CREATE TABLE IF NOT EXISTS articles (
    id TEXT PRIMARY KEY,
    url TEXT UNIQUE NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('SITEMAP', 'CUSTOM_DOC')),
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    folder TEXT NOT NULL,
    raw_html TEXT NOT NULL DEFAULT '',
    clean_markdown TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    sitemap_lastmod TEXT NULL,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'REMOVED')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    removed_at TEXT NULL
);

CREATE TABLE IF NOT EXISTS article_images (
    id TEXT PRIMARY KEY,
    article_id TEXT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    image_url TEXT NOT NULL,
    image_hash TEXT NOT NULL,
    local_path TEXT NOT NULL,
    alt_text TEXT NOT NULL DEFAULT '',
    caption_json TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'REMOVED')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS article_chunks (
    id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('ARTICLE_TEXT', 'IMAGE_CAPTION', 'EXPERT_KNOWLEDGE')),
    article_id TEXT NULL REFERENCES articles(id) ON DELETE CASCADE,
    expert_knowledge_id TEXT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding_blob BLOB NOT NULL,
    metadata_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'REMOVED'))
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    title,
    category,
    folder,
    content
);

CREATE TABLE IF NOT EXISTS brain_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expert_tasks (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    caller_service TEXT NOT NULL CHECK (caller_service IN ('UI', 'TASK2_INBOX', 'TASK3_SOW', 'API')),
    context_json TEXT NULL,
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'RESOLVED', 'DISMISSED')),
    expert_answer TEXT NULL,
    answered_by TEXT NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT NULL
);

CREATE TABLE IF NOT EXISTS expert_knowledge (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES expert_tasks(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    deactivated_at TEXT NULL
);

CREATE TABLE IF NOT EXISTS llm_telemetry (
    id TEXT PRIMARY KEY,
    operation TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_id TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    cost_inr REAL NOT NULL,
    latency_ms INTEGER NOT NULL,
    success INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_articles_status ON articles(status);
CREATE INDEX IF NOT EXISTS idx_chunks_article_id ON article_chunks(article_id);
CREATE INDEX IF NOT EXISTS idx_chunks_status ON article_chunks(status);
CREATE INDEX IF NOT EXISTS idx_crawl_pages_job_status ON crawl_pages(job_id, status);
"""


DEFAULT_BRAIN_CONFIG: dict[str, str] = {
    "company_name": "Brilliant Directories",
    "product_name": "Brilliant Directories Platform",
    "soul_instructions": (
        "Answer strictly from verified help center articles, screenshot descriptions, "
        "and active human expert knowledge. Cite article titles and URLs. If evidence "
        "is missing or inconclusive, honestly say you do not know and escalate."
    ),
    "escalation_threshold": "0.15",
}


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


async def open_db(db_path: Path) -> aiosqlite.Connection:
    """Open an async SQLite connection with row factory and WAL mode."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(str(db_path))
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA foreign_keys = ON;")
    await conn.execute("PRAGMA journal_mode = WAL;")
    return conn


async def init_db(db_path: Path) -> None:
    """Create database tables, FTS5 index, and seed default brain_config."""
    conn = await open_db(db_path)
    try:
        await conn.executescript(SCHEMA_SQL)
        columns = await conn.execute("PRAGMA table_info(llm_telemetry)")
        if "execution_mode" not in {row[1] for row in await columns.fetchall()}:
            await conn.execute("ALTER TABLE llm_telemetry ADD COLUMN execution_mode TEXT DEFAULT 'UNVERIFIED'")
        jobs = await conn.execute("PRAGMA table_info(crawl_jobs)")
        if "skipped_images" not in {row[1] for row in await jobs.fetchall()}:
            await conn.execute("ALTER TABLE crawl_jobs ADD COLUMN skipped_images INTEGER NOT NULL DEFAULT 0")
        now = utc_now_iso()
        for key, value in DEFAULT_BRAIN_CONFIG.items():
            await conn.execute(
                """
                INSERT OR IGNORE INTO brain_config (key, value, updated_at)
                VALUES (?, ?, ?)
                """,
                (key, value, now),
            )
        await conn.commit()
    finally:
        await conn.close()
