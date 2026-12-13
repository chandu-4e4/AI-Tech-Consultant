"""Crawl and daily incremental sync endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.db.database import open_db
from app.models.schemas import (
    ApiResponse,
    CrawlJobSummary,
    CrawlStartRequest,
    SyncDiffSummary,
)
from app.services.crawler import CrawlerService
from app.services.sync_scheduler import DailySyncScheduler


router = APIRouter(prefix="/api/v1", tags=["crawl-sync"])


@router.post("/crawl/start", response_model=ApiResponse[CrawlJobSummary])
async def start_or_resume_crawl(
    payload: CrawlStartRequest,
    request: Request,
) -> ApiResponse[CrawlJobSummary]:
    """Start a polite sitemap crawl or resume an interrupted crawl job."""
    settings = request.app.state.settings
    vector_store = request.app.state.vector_store
    vision_service = request.app.state.vision_service
    crawler = CrawlerService(settings, vector_store, vision_service=vision_service)

    conn = await open_db(settings.db_path)
    try:
        try:
            summary = await crawler.run_full_crawl(
                conn,
                sitemap_url=payload.sitemap_url,
                resume_job_id=payload.resume_job_id,
                max_pages=payload.max_pages,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return ApiResponse[CrawlJobSummary](
            success=True,
            message=f"Crawl job {summary.id} finished with status {summary.status}.",
            data=summary,
        )
    finally:
        await conn.close()


@router.get("/crawl/jobs/{job_id}", response_model=ApiResponse[CrawlJobSummary])
async def get_crawl_job(job_id: str, request: Request) -> ApiResponse[CrawlJobSummary]:
    """Return status and progress counts for a crawl or sync job."""
    settings = request.app.state.settings
    vector_store = request.app.state.vector_store
    vision_service = request.app.state.vision_service
    crawler = CrawlerService(settings, vector_store, vision_service=vision_service)

    conn = await open_db(settings.db_path)
    try:
        summary = await crawler.get_job_summary(conn, job_id)
        if summary is None:
            raise HTTPException(status_code=404, detail=f"Crawl job {job_id} not found")
        return ApiResponse[CrawlJobSummary](
            success=True,
            message="Crawl job retrieved.",
            data=summary,
        )
    finally:
        await conn.close()


@router.post("/sync/trigger", response_model=ApiResponse[SyncDiffSummary])
async def trigger_sync(
    request: Request,
    sitemap_url: str | None = None,
) -> ApiResponse[SyncDiffSummary]:
    """Start or join a background sync. Poll /crawl/jobs/{job_id} for progress."""
    manager: DailySyncScheduler = request.app.state.scheduler
    try:
        job_id = await manager.trigger(sitemap_url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    job = (await get_crawl_job(job_id, request)).data
    assert job is not None
    return ApiResponse[SyncDiffSummary](
        message="Sync snapshot. Poll the crawl job for final counts.",
        data=SyncDiffSummary(
            job_id=job.id, sitemap_url=job.sitemap_url, status=job.status,
            added=job.added_count, updated=job.updated_count, removed=job.removed_count,
            unchanged=job.processed_urls - job.added_count - job.updated_count,
            failed=job.failed_count, skipped_images=job.skipped_images,
        ),
    )


@router.post("/sync/{job_id}/cancel", response_model=ApiResponse[CrawlJobSummary])
async def cancel_sync(job_id: str, request: Request) -> ApiResponse[CrawlJobSummary]:
    """Stop only the specified active sync and return its durable status."""
    manager: DailySyncScheduler = request.app.state.scheduler
    if not await manager.cancel(job_id):
        raise HTTPException(404, "No matching active sync on this worker")
    return await get_crawl_job(job_id, request)
