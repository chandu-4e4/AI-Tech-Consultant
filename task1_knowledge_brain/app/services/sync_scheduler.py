"""Daily incremental sitemap sync (ADDED / UPDATED / UNCHANGED / REMOVED)."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import hashlib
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
        self._vision = vision_service
        self._crawler = CrawlerService(settings, vector_store, vision_service=vision_service)

    async def reserve(self, conn: aiosqlite.Connection, target: str) -> str:
        job_id = str(uuid.uuid4())
        await conn.execute(
            "INSERT INTO crawl_jobs(id,sitemap_url,job_type,status,started_at) "
            "VALUES (?,?,'DAILY_SYNC','RUNNING',?)", (job_id, target, utc_now_iso())
        )
        await conn.commit()
        return job_id

    async def run_incremental_sync(
        self,
        conn: aiosqlite.Connection,
        sitemap_url: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        *,
        reserved_id: str | None = None,
    ) -> SyncDiffSummary:
        """Commit every page together with its checkpoint."""
        target_sitemap = validate_http_url(sitemap_url or self._settings.kb_sitemap_url)
        job_id = reserved_id or await self.reserve(conn, target_sitemap)
        fetcher: PoliteHttpFetcher | None = None

        added = 0
        updated = 0
        unchanged = 0
        removed = 0
        failed = 0

        try:
            fetcher = PoliteHttpFetcher(self._settings, client=http_client)
            entries = await self._crawler.collect_sitemap_entries(fetcher, target_sitemap)
            if not entries:
                raise ValueError("Empty sitemap; refusing to purge knowledge")
            await conn.execute("UPDATE crawl_jobs SET total_urls=? WHERE id=?", (len(entries), job_id))
            await conn.commit()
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

            for url, entry in sitemap_map.items():
                matched_row = existing_by_url.get(url)
                fetcher.image_cache.clear()
                await conn.execute("SAVEPOINT sync_page")
                try:
                    html = await fetcher.fetch_text(url)
                    parsed = parse_article_html(html, url)
                    if self._vision:
                        parsed = await fetcher.allowed_images(parsed)

                    if matched_row is not None and matched_row["status"] == "ACTIVE":
                        old = await conn.execute(
                            "SELECT image_url, image_hash, alt_text, prompt_version FROM article_images "
                            "WHERE article_id=? AND status='ACTIVE'", (matched_row["id"],)
                        )
                        previous = {r[0]: (r[1], r[2], r[3].split(":")[0]) for r in await old.fetchall()}
                        mode = "mock" if self._settings.offline_mock_mode else "live"
                        if not self._vision:
                            mode = "uncaptioned"
                        current = {}
                        for src, alt in parsed.image_items:
                            if self._vision:
                                data = await fetcher.fetch_bytes(src)
                                fetcher.image_cache[src] = data
                                digest = hashlib.sha256(data[0]).hexdigest()
                            else:
                                digest = hashlib.sha256(src.encode()).hexdigest()
                            current[src] = (digest, alt, mode)
                        if previous == current and str(matched_row["content_hash"]) == parsed.content_hash:
                            # Update lastmod timestamp if sitemap added one without body changes
                            if entry.lastmod and entry.lastmod != matched_row["sitemap_lastmod"]:
                                await conn.execute(
                                    "UPDATE articles SET sitemap_lastmod = ?, updated_at = ? WHERE id = ?",
                                    (entry.lastmod, utc_now_iso(), str(matched_row["id"])),
                                )
                            unchanged += 1
                            needs_update = False
                        else:
                            needs_update = True
                    else:
                        needs_update = True

                    if needs_update:
                        _, was_added = await self._crawler.upsert_parsed_article(
                            conn, parsed, entry.lastmod, fetcher=fetcher
                        )
                        if was_added or (matched_row is not None and matched_row["status"] == "REMOVED"):
                            added += 1
                        else:
                            updated += 1
                except Exception as exc:
                    await conn.execute("ROLLBACK TO sync_page")
                    await conn.execute(
                        "INSERT INTO crawl_pages(job_id,url,status,retry_count,last_error,updated_at) "
                        "VALUES (?,?,'FAILED',1,?,?)", (job_id, url, str(exc)[:500], utc_now_iso())
                    )
                    failed += 1
                await conn.execute(
                    "UPDATE crawl_jobs SET processed_urls=?, added_count=?, updated_count=?, "
                    "skipped_images=? WHERE id=?",
                    (added + updated + unchanged, added, updated, fetcher.skipped_images, job_id),
                )
                # The outermost SQLite savepoint commits both data and counters.
                await conn.execute("RELEASE sync_page")

            # Never remove old knowledge on an interrupted or incomplete scan.
            await conn.execute("BEGIN IMMEDIATE")
            if not failed:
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
                        await conn.execute("UPDATE article_images SET status='REMOVED' WHERE article_id=?", (article_id,))
                        await self._vector_store.purge_article_chunks(conn, article_id)
                        removed += 1

            await conn.execute(
                """
                UPDATE crawl_jobs
                SET status = ?, error_message = ?,
                    skipped_images = ?, total_urls = ?,
                    processed_urls = ?,
                    added_count = ?,
                    updated_count = ?,
                    removed_count = ?,
                    finished_at = ?
                WHERE id = ?
                """,
                ("FAILED" if failed else "COMPLETED", f"{failed} failed pages" if failed else None,
                 fetcher.skipped_images, len(entries), added + updated + unchanged, added, updated, removed, utc_now_iso(), job_id),
            )
            await conn.commit()

            return SyncDiffSummary(
                status="FAILED" if failed else "COMPLETED",
                job_id=job_id,
                sitemap_url=target_sitemap,
                added=added,
                updated=updated,
                unchanged=unchanged,
                removed=removed,
                failed=failed,
                skipped_images=fetcher.skipped_images,
            )
        except asyncio.CancelledError:
            await conn.rollback()
            await pause_sync(conn, job_id, "Cancelled or interrupted during shutdown")
            raise
        except Exception as exc:
            await conn.rollback()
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
            if fetcher is not None:
                await fetcher.close()


async def pause_sync(conn: aiosqlite.Connection, job_id: str | None, reason: str) -> None:
    await conn.execute(
        "UPDATE crawl_jobs SET status='PAUSED', finished_at=?, error_message=? "
        "WHERE job_type='DAILY_SYNC' AND status='RUNNING' AND (? IS NULL OR id=?)",
        (utc_now_iso(), reason, job_id, job_id),
    )
    await conn.commit()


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

        self._gate = asyncio.Lock()
        self._worker: asyncio.Task[SyncDiffSummary] | None = None
        self._supervisor: asyncio.Task[None] | None = None
        self._job_id: str | None = None
        self._closing = False

    def _claim(self) -> sqlite3.Connection | None:
        """A crash releases this OS-backed lock without locking the knowledge DB."""
        guard = sqlite3.connect(str(self._settings.db_path) + ".sync.db", timeout=0)
        try:
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            guard.close()
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                return None
            raise
        return guard

    async def trigger(self, sitemap_url: str | None = None) -> str:
        target = validate_http_url(sitemap_url or self._settings.kb_sitemap_url)
        async with self._gate:
            if self._closing:
                raise RuntimeError("Shutting down")
            if self._supervisor and not self._supervisor.done() and self._job_id:
                return self._job_id
            guard = self._claim()
            if guard is None:
                db = await open_db(self._settings.db_path)
                try:
                    cur = await db.execute(
                        "SELECT id FROM crawl_jobs WHERE job_type='DAILY_SYNC' AND status='RUNNING'"
                    )
                    row = await cur.fetchone()
                    if row:
                        return str(row[0])
                    raise ValueError("Sync worker is starting or stopping. Refresh status.")
                finally:
                    await db.close()
            conn: aiosqlite.Connection | None = None
            try:
                conn = await open_db(self._settings.db_path)
                await pause_sync(conn, None, "Previous worker interrupted")
                job_id = await self._sync_service.reserve(conn, target)
                self._job_id = job_id
                self._worker = asyncio.create_task(
                    self._sync_service.run_incremental_sync(conn, target, reserved_id=job_id)
                )
                self._supervisor = asyncio.create_task(self._watch(self._worker, conn, guard, job_id))
                return job_id
            except BaseException:
                guard.close()
                if conn is not None:
                    await conn.close()
                raise

    async def _watch(
        self, worker: asyncio.Task[SyncDiffSummary], conn: aiosqlite.Connection,
        guard: sqlite3.Connection, job_id: str,
    ) -> None:
        try:
            await worker
        except asyncio.CancelledError:
            # Includes cancellation before the worker's first instruction.
            await conn.rollback()
            await pause_sync(conn, job_id, "Cancelled before completion")
        except Exception as exc:
            logging.getLogger(__name__).exception("Sync %s failed", job_id)
            await conn.rollback()
            await conn.execute(
                "UPDATE crawl_jobs SET status='FAILED', finished_at=?, error_message=? "
                "WHERE id=? AND status='RUNNING'", (utc_now_iso(), str(exc)[:500], job_id)
            )
            await conn.commit()
        finally:
            try:
                await conn.close()
            finally:
                guard.close()

    async def cancel(self, job_id: str) -> bool:
        async with self._gate:
            if job_id != self._job_id or not self._worker or self._worker.done():
                return False
            self._worker.cancel()
            if self._supervisor:
                await asyncio.shield(self._supervisor)
            return True

    async def _scheduled_job(self) -> None:
        await self.trigger()

    async def start(self) -> None:
        self._closing = False
        guard = self._claim()
        if guard is not None:
            try:
                conn = await open_db(self._settings.db_path)
                try:
                    await pause_sync(conn, None, "Interrupted before restart. Run a new sync to recheck.")
                finally:
                    await conn.close()
            finally:
                guard.close()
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

    async def shutdown(self) -> None:
        self._closing = True
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
        async with self._gate:
            if self._worker and not self._worker.done():
                self._worker.cancel()
            if self._supervisor:
                await asyncio.shield(self._supervisor)
