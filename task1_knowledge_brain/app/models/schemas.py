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
    skipped_images: int = 0
    error_message: str | None = None
    started_at: str
    finished_at: str | None = None


class SyncDiffSummary(BaseModel):
    """Outcome summary of an incremental sitemap sync run."""

    job_id: str
    sitemap_url: str
    status: Literal["RUNNING", "PAUSED", "COMPLETED", "FAILED"] = "COMPLETED"
    added: int
    updated: int
    unchanged: int
    removed: int
    failed: int
    skipped_images: int = 0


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


class ImageCaptionOutput(BaseModel):
    """Structured multimodal screenshot caption output from Claude Vision."""

    summary: str = Field(min_length=1)
    menu_path: str = ""
    ui_elements: list[str] = Field(default_factory=list)
    settings_shown: list[str] = Field(default_factory=list)
    visible_text: str = ""


class QueryRewriteOutput(BaseModel):
    """Structured search query expansion output."""

    queries: list[str] = Field(default_factory=list)


class RagSynthesisOutput(BaseModel):
    """Structured Q&A synthesis output from Claude."""

    answered: bool
    confidence: Literal["HIGH", "MEDIUM", "LOW", "UNKNOWN"]
    answer: str = Field(min_length=1)
    cited_chunk_ids: list[str] = Field(default_factory=list)
    missing_info_note: str = ""


class CustomDocumentRequest(BaseModel):
    """Request to ingest a custom knowledge document."""

    title: str = Field(min_length=1, max_length=300)
    category: str = Field(default="Custom SOP", min_length=1, max_length=120)
    folder: str = Field(default="Internal Docs", min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=200000)
    url: str | None = None


class AskRequest(BaseModel):
    """Grounded chatbot question request."""

    question: str = Field(min_length=1, max_length=2000)
    caller_service: Literal["UI", "TASK2_INBOX", "TASK3_SOW", "API"] = "API"
    category: str | None = None
    top_k: int = Field(default=6, ge=1, le=20)
    model_override: str | None = None
    auto_escalate: bool = True


class CitationItem(BaseModel):
    """Grounded source citation returned with an answer."""

    chunk_id: str
    source_kind: Literal["ARTICLE_TEXT", "IMAGE_CAPTION", "EXPERT_KNOWLEDGE"]
    article_id: str | None = None
    title: str
    url: str | None = None
    category: str
    folder: str
    snippet: str
    image_urls: list[str] = Field(default_factory=list)
    image_captions: list[str] = Field(default_factory=list)


class AskResponseData(BaseModel):
    """Grounded chatbot response including citations and optional escalation."""

    question: str
    answered: bool
    confidence: Literal["HIGH", "MEDIUM", "LOW", "UNKNOWN"]
    answer: str
    citations: list[CitationItem] = Field(default_factory=list)
    escalation_task_id: str | None = None
    missing_info_note: str = ""
    model_used: str = ""
    prompt_version: str = ""


class EscalationCreateRequest(BaseModel):
    """Manual escalation creation (e.g., user flags an answer in chat)."""

    question: str = Field(min_length=1, max_length=2000)
    caller_service: Literal["UI", "TASK2_INBOX", "TASK3_SOW", "API"] = "UI"
    note: str = ""


class EscalationResolveRequest(BaseModel):
    """Human expert resolution payload."""

    expert_answer: str = Field(min_length=1, max_length=20000)
    answered_by: str = Field(default="Human Expert", min_length=1, max_length=120)


class EscalationTaskItem(BaseModel):
    """Escalation task + linked learned knowledge state."""

    id: str
    question: str
    caller_service: Literal["UI", "TASK2_INBOX", "TASK3_SOW", "API"]
    context_json: str | None = None
    status: Literal["OPEN", "RESOLVED", "DISMISSED"]
    expert_answer: str | None = None
    answered_by: str | None = None
    created_at: str
    resolved_at: str | None = None
    knowledge_id: str | None = None
    knowledge_active: bool = False


class BrainConfigUpdate(BaseModel):
    """Update payload for Task 1 brain soul / persona settings."""

    company_name: str = Field(min_length=1, max_length=120)
    product_name: str = Field(min_length=1, max_length=120)
    soul_instructions: str = Field(min_length=1, max_length=4000)
    escalation_threshold: str = Field(min_length=1, max_length=20)


class ModelMetricRow(BaseModel):
    """Aggregated telemetry for one operation/model/prompt_version combination."""

    execution_mode: str = "UNVERIFIED"
    operation: str
    model: str
    prompt_version: str
    calls: int
    success_count: int
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: float
    total_cost_inr: float
    avg_latency_ms: float


class MetricsSummary(BaseModel):
    """Telemetry summary returned by /api/v1/metrics."""

    total_calls: int
    total_cost_usd: float
    total_cost_inr: float
    breakdown: list[ModelMetricRow] = Field(default_factory=list)
