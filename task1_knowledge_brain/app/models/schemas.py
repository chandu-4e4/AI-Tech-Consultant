"""Strict Pydantic v2 schemas for Task 1 API and internal contracts."""

from __future__ import annotations

from typing import Generic, Literal, TypeVar
from pydantic import BaseModel, Field


T = TypeVar("T")


class ErrorDetail(BaseModel):
    """Standardized API error payload."""

    code: Literal[
        "INVALID_INPUT",
        "NOT_FOUND",
        "APPROVAL_REQUIRED",
        "INVALID_STATE_TRANSITION",
        "KB_UNAVAILABLE",
        "LLM_ERROR",
        "SCHEMA_VALIDATION_FAILED",
        "RATE_LIMITED",
        "INTERNAL_ERROR",
    ]
    details: str


class ApiResponse(BaseModel, Generic[T]):
    """Standard JSON response envelope across all services (spec.md 3.4)."""

    success: bool = True
    message: str
    data: T | None = None
    error: ErrorDetail | None = None


class HealthData(BaseModel):
    """Health and knowledge store status summary."""

    service: str = "task1_knowledge_brain"
    status: Literal["healthy", "degraded"]
    active_articles: int
    removed_articles: int
    active_chunks: int
    active_images: int
    open_escalations: int
    last_crawl_job: dict[str, str | int | None] | None = None


class CrawlStartRequest(BaseModel):
    """Request body to start or resume a polite full crawl."""

    sitemap_url: str | None = None
    resume_job_id: str | None = None
    max_pages: int | None = Field(default=None, ge=1, le=5000)


class CrawlJobSummary(BaseModel):
    """Status summary for a crawl or incremental sync job."""

    id: str
    sitemap_url: str
    job_type: Literal["FULL_CRAWL", "DAILY_SYNC"]
    status: Literal["RUNNING", "PAUSED", "COMPLETED", "FAILED"]
    total_urls: int
    processed_urls: int
    added_count: int
    updated_count: int
    removed_count: int
    failed_count: int = 0
    error_message: str | None = None
    started_at: str
    finished_at: str | None = None


class SyncDiffSummary(BaseModel):
    """Outcome summary of an incremental sitemap sync run."""

    job_id: str
    sitemap_url: str
    added: int
    updated: int
    unchanged: int
    removed: int
    failed: int


class ArticleSummary(BaseModel):
    """Compact article representation for listing endpoints."""

    id: str
    url: str
    source_type: Literal["SITEMAP", "CUSTOM_DOC"]
    title: str
    category: str
    folder: str
    status: Literal["ACTIVE", "REMOVED"]
    updated_at: str


class ArticleImageDetail(BaseModel):
    """Stored image metadata for an article."""

    id: str
    image_url: str
    local_path: str
    alt_text: str
    caption_json: str
    status: Literal["ACTIVE", "REMOVED"]


class ArticleDetail(ArticleSummary):
    """Full article detail including markdown and linked images."""

    clean_markdown: str
    content_hash: str
    sitemap_lastmod: str | None = None
    images: list[ArticleImageDetail] = Field(default_factory=list)


class SearchRequest(BaseModel):
    """Hybrid search request payload."""

    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    category: str | None = None


class SearchHit(BaseModel):
    """Single ranked retrieval hit from hybrid vector + FTS5 search."""

    chunk_id: str
    source_kind: Literal["ARTICLE_TEXT", "IMAGE_CAPTION", "EXPERT_KNOWLEDGE"]
    article_id: str | None = None
    title: str
    url: str | None = None
    category: str
    folder: str
    content: str
    score: float
    image_urls: list[str] = Field(default_factory=list)


class SearchResponseData(BaseModel):
    """Hybrid search results wrapper."""

    query: str
    hits: list[SearchHit]
