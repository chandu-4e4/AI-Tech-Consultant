"""Health and operational status endpoint for Task 1."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.db.database import open_db
from app.models.schemas import ApiResponse, HealthData


router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health", response_model=ApiResponse[HealthData])
async def health_check(request: Request) -> ApiResponse[HealthData]:
    """Return service health and live SQLite knowledge store counts."""
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        async def _count(sql: str) -> int:
            cur = await conn.execute(sql)
            row = await cur.fetchone()
            return int(row[0]) if row else 0

        active_articles = await _count("SELECT COUNT(*) FROM articles WHERE status = 'ACTIVE'")
        removed_articles = await _count("SELECT COUNT(*) FROM articles WHERE status = 'REMOVED'")
        active_chunks = await _count("SELECT COUNT(*) FROM article_chunks WHERE status = 'ACTIVE'")
        active_images = await _count("SELECT COUNT(*) FROM article_images WHERE status = 'ACTIVE'")
        open_escalations = await _count("SELECT COUNT(*) FROM expert_tasks WHERE status = 'OPEN'")

        job_cur = await conn.execute(
            """
            SELECT id, job_type, status, total_urls, processed_urls, added_count, updated_count, removed_count, started_at, finished_at
            FROM crawl_jobs
            ORDER BY started_at DESC
            LIMIT 1
            """
        )
        job_row = await job_cur.fetchone()
        last_job: dict[str, str | int | None] | None = dict(job_row) if job_row else None

        return ApiResponse[HealthData](
            success=True,
            message="Task 1 Knowledge Brain is healthy.",
            data=HealthData(
                status="healthy",
                active_articles=active_articles,
                removed_articles=removed_articles,
                active_chunks=active_chunks,
                active_images=active_images,
                open_escalations=open_escalations,
                last_crawl_job=last_job,
            ),
        )
    finally:
        await conn.close()
