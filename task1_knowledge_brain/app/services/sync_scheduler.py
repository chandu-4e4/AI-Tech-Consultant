"""Daily incremental sitemap sync (ADDED / UPDATED / UNCHANGED / REMOVED)."""

from __future__ import annotations

import uuid
import aiosqlite
import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import Settings
from app.db.database import open_db, utc_now_iso
from app.db.vector_store import HybridVectorStore
from app.models.schemas import SyncDiffSummary
from app.services.crawler import (
    CrawlerService,
    PoliteHttpFetcher,
    parse_article_html,
    validate_http_url,
)
from app.services.vision import VisionService


class SyncService:
    """Compares live sitemap against stored articles and updates only deltas."""

    def __init__(
        self,
        settings: Settings,
        vector_store: HybridVectorStore,
        vision_service: VisionService | None = None,
    ) -> None:
        self._settings = settings
        self._vector_store = vector_store
        self._crawler = CrawlerService(settings, vector_store, vision_service=vision_service)

    async def run_incremental_sync(
        self,
        conn: aiosqlite.Connection,
        sitemap_url: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> SyncDiffSummary:
        """Fetch sitemap, detect ADDED/UPDATED/UNCHANGED/REMOVED, and apply atomic updates."""
        target_sitemap = validate_http_url(sitemap_url or self._settings.kb_sitemap_url)
        job_id = str(uuid.uuid4())
        now = utc_now_iso()
        fetcher = PoliteHttpFetcher(self._settings, client=http_client)

        await conn.execute(
            """
            INSERT INTO crawl_jobs (
                id, sitemap_url, job_type, status, total_urls,
                processed_urls, added_count, updated_count, removed_count, started_at
            ) VALUES (?, ?, 'DAILY_SYNC', 'RUNNING', 0, 0, 0, 0, 0, ?)
            """,
            (job_id, target_sitemap, now),
        )
        await conn.commit()

        added = 0
        updated = 0
        unchanged = 0
        removed = 0
        failed = 0

        try:
            entries = await self._crawler.collect_sitemap_entries(fetcher, target_sitemap)
            sitemap_map = {e.url: e for e in entries}

            cur = await conn.execute(
                """
                SELECT id, url, content_hash, sitemap_lastmod, status
                FROM articles
                WHERE source_type = 'SITEMAP'
                """
            )
            existing_rows = await cur.fetchall()
            existing_by_url = {str(r["url"]): r for r in existing_rows}

            # 1. Process REMOVED articles first (active in DB, absent from sitemap)
            for url, row in existing_by_url.items():
                if row["status"] == "ACTIVE" and url not in sitemap_map:
                    article_id = str(row["id"])
                    await conn.execute(
                        """
                        UPDATE articles
                        SET status = 'REMOVED', removed_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (utc_now_iso(), utc_now_iso(), article_id),
                    )
                    await self._vector_store.purge_article_chunks(conn, article_id)
                    removed += 1

            # 2. Process ADDED / UPDATED / UNCHANGED
            for url, entry in sitemap_map.items():
                matched_row = existing_by_url.get(url)
                if matched_row is not None and matched_row["status"] == "ACTIVE":
                    stored_lastmod = matched_row["sitemap_lastmod"]
                    if entry.lastmod and stored_lastmod and entry.lastmod == stored_lastmod:
                        unchanged += 1
                        continue

                try:
                    html = await fetcher.fetch_text(url)
                    parsed = parse_article_html(html, url)

                    if matched_row is not None and matched_row["status"] == "ACTIVE":
                        if str(matched_row["content_hash"]) == parsed.content_hash:
                            # Update lastmod timestamp if sitemap added one without body changes
                            if entry.lastmod and entry.lastmod != matched_row["sitemap_lastmod"]:
                                await conn.execute(
                                    "UPDATE articles SET sitemap_lastmod = ?, updated_at = ? WHERE id = ?",
                                    (entry.lastmod, utc_now_iso(), str(matched_row["id"])),
                                )
                            unchanged += 1
                            continue

                    _, was_added = await self._crawler.upsert_parsed_article(
                        conn, parsed, entry.lastmod, fetcher=fetcher
                    )
                    if was_added or (matched_row is not None and matched_row["status"] == "REMOVED"):
                        added += 1
                    else:
                        updated += 1
                except Exception:
                    failed += 1

            await conn.execute(
                """
                UPDATE crawl_jobs
                SET status = 'COMPLETED',
                    total_urls = ?,
                    processed_urls = ?,
                    added_count = ?,
                    updated_count = ?,
                    removed_count = ?,
                    finished_at = ?
                WHERE id = ?
                """,
                (len(entries), added + updated + unchanged, added, updated, removed, utc_now_iso(), job_id),
            )
            await conn.commit()

            return SyncDiffSummary(
                job_id=job_id,
                sitemap_url=target_sitemap,
                added=added,
                updated=updated,
                unchanged=unchanged,
                removed=removed,
                failed=failed,
            )
        except Exception as exc:
            await conn.execute(
                """
                UPDATE crawl_jobs
                SET status = 'FAILED', error_message = ?, finished_at = ?
                WHERE id = ?
                """,
                (str(exc)[:500], utc_now_iso(), job_id),
            )
            await conn.commit()
            raise
        finally:
            await fetcher.close()


class DailySyncScheduler:
    """Manages APScheduler 24-hour background sync job."""

    def __init__(
        self,
        settings: Settings,
        vector_store: HybridVectorStore,
        vision_service: VisionService | None = None,
    ) -> None:
        self._settings = settings
        self._sync_service = SyncService(settings, vector_store, vision_service=vision_service)
        self._scheduler = AsyncIOScheduler()

    async def _scheduled_job(self) -> None:
        conn = await open_db(self._settings.db_path)
        try:
            await self._sync_service.run_incremental_sync(conn)
        finally:
            await conn.close()

    def start(self) -> None:
        if not self._settings.daily_sync_enabled:
            return
        if not self._scheduler.running:
            self._scheduler.add_job(
                self._scheduled_job,
                trigger="interval",
                hours=24,
                id="daily_sitemap_sync",
                replace_existing=True,
            )
            self._scheduler.start()

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
