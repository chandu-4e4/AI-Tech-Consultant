"""Exercise lifecycle boundaries using a closed, deterministic sitemap."""
import asyncio
import sqlite3
import threading

import aiosqlite
import pytest
from fastapi.testclient import TestClient
from bs4 import BeautifulSoup

from app.config import Settings
from app.main import create_app
from app.db.vector_store import HybridVectorStore
from app.services.crawler import PoliteHttpFetcher


@pytest.fixture
def blocked_page(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    # No network in this fixture. Avoid host-specific TLS key logging paths.
    monkeypatch.delenv("SSLKEYLOGFILE", raising=False)
    reached = threading.Event()

    async def fetch(self: PoliteHttpFetcher, url: str, check_robots: bool = True,
                    max_retries: int = 3) -> str:
        if url.endswith(".xml"):
            return ("<urlset><url><loc>https://example.org/one</loc></url>"
                    "<url><loc>https://example.org/two</loc></url></urlset>")
        if url.endswith("/one"):
            return "<article><h1>First article</h1><p>Saved content.</p></article>"
        assert url.endswith("/two")
        reached.set()
        await asyncio.Event().wait()
        raise AssertionError("Expected cancellation")

    monkeypatch.setattr(PoliteHttpFetcher, "fetch_text", fetch)
    return reached


def test_background_progress_duplicate_and_cancel(
    test_settings: Settings, blocked_page: threading.Event
) -> None:
    with TestClient(create_app(test_settings)) as client:
        response = client.post("/admin/sync", follow_redirects=False)
        assert response.status_code == 303
        assert blocked_page.wait(5)
        assert client.get("/api/v1/health").status_code == 200
        job = client.post("/api/v1/sync/trigger").json()["data"]
        assert job["status"] == "RUNNING" and job["added"] == 1
        job_id = job["job_id"]
        url = f"/api/v1/crawl/jobs/{job_id}"
        snapshot = client.get(url).json()["data"]
        assert (snapshot["processed_urls"], snapshot["total_urls"]) == (1, 2)
        html = client.get("/admin").text
        assert "Cancel sync" in html and "1 / 2 processed" in html
        assert client.post("/api/v1/sync/wrong/cancel").status_code == 404
        # A second app cannot mistake another live worker for a stale run.
        with TestClient(create_app(test_settings)) as other:
            assert other.post("/api/v1/sync/trigger").json()["data"]["job_id"] == job_id
            assert other.get(url).json()["data"]["status"] == "RUNNING"
        cancelled = client.post(f"/api/v1/sync/{job_id}/cancel").json()["data"]
        assert cancelled["status"] == "PAUSED" and cancelled["finished_at"]
        assert "Cancel sync" not in client.get("/admin").text
        assert len(client.get("/api/v1/articles").json()["data"]) == 1
        db = sqlite3.connect(test_settings.db_path)
        try:
            assert db.execute("SELECT COUNT(*) FROM crawl_jobs").fetchone()[0] == 1
        finally:
            db.close()


def test_shutdown_releases_worker(test_settings: Settings, blocked_page: threading.Event) -> None:
    with TestClient(create_app(test_settings)) as client:
        job_id = client.post("/api/v1/sync/trigger").json()["data"]["job_id"]
        assert blocked_page.wait(5)
    db = sqlite3.connect(test_settings.db_path)
    try:
        assert db.execute("SELECT status,processed_urls FROM crawl_jobs WHERE id=?", (job_id,)).fetchone() == (
            "PAUSED", 1
        )
    finally:
        db.close()
    with TestClient(create_app(test_settings)) as client:
        new_id = client.post("/api/v1/sync/trigger").json()["data"]["job_id"]
        assert new_id != job_id
        client.post(f"/admin/sync/{new_id}/cancel")
        assert client.get(f"/api/v1/crawl/jobs/{new_id}").json()["data"]["status"] == "PAUSED"


def test_restart_recovery_scoped_to_running_sync(test_settings: Settings) -> None:
    db = sqlite3.connect(test_settings.db_path)
    try:
        db.executemany(
            "INSERT INTO crawl_jobs(id,job_type,status,started_at,sitemap_url,processed_urls) "
            "VALUES (?,?,?,'2026-01-01','https://example.org/sitemap.xml',3)",
            [("stale","DAILY_SYNC","RUNNING"), ("other","FULL_CRAWL","RUNNING"),
             ("done","DAILY_SYNC","COMPLETED")],
        )
        db.commit()
        with TestClient(create_app(test_settings)) as client:
            summary = client.get("/api/v1/crawl/jobs/stale").json()["data"]
            assert summary["status"] == "PAUSED" and summary["processed_urls"] == 3
            assert summary["finished_at"] and "restart" in summary["error_message"]
            assert dict(db.execute("SELECT id,status FROM crawl_jobs")) == {
                "stale": "PAUSED", "other": "RUNNING", "done": "COMPLETED"
            }
    finally:
        db.close()


def test_cancel_during_article_write_rolls_back(
    test_settings: Settings, blocked_page: threading.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    writing = threading.Event()

    async def stall(self: HybridVectorStore, conn: aiosqlite.Connection,
                    article_id: str, chunks: object) -> None:
        # The article exists inside the worker transaction, before chunk replacement.
        cur = await conn.execute("SELECT 1 FROM articles WHERE id=?", (article_id,))
        assert await cur.fetchone() is not None
        writing.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(HybridVectorStore, "replace_article_chunks", stall)
    with TestClient(create_app(test_settings)) as client:
        job_id = client.post("/api/v1/sync/trigger").json()["data"]["job_id"]
        assert writing.wait(5)
        assert client.get("/api/v1/articles").json()["data"] == []
        result = client.post(f"/api/v1/sync/{job_id}/cancel").json()["data"]
        assert result["status"] == "PAUSED" and result["processed_urls"] == 0
        assert client.get("/api/v1/articles").json()["data"] == []

@pytest.mark.parametrize(
    "status,total,processed,failures,attempted",
    [
        ("RUNNING", 0, 0, 0, None),
        ("RUNNING", 10, 3, 2, 5),
        ("PAUSED", 0, 0, 0, None),
        ("PAUSED", 10, 4, 1, 5),
        ("COMPLETED", 10, 10, 0, 10),
        ("FAILED", 10, 7, 3, 10),
    ],
)
def test_admin_existing_job_progress(
    test_settings: Settings, status: str, total: int, processed: int,
    failures: int, attempted: int | None,
) -> None:
    with TestClient(create_app(test_settings)) as client:
        # Insert after startup so recovery does not pause the simulated running job.
        db = sqlite3.connect(test_settings.db_path)
        try:
            db.execute(
                "INSERT INTO crawl_jobs(id,job_type,status,started_at,sitemap_url,total_urls,processed_urls) "
                "VALUES ('sample',?,?,'2026-01-01','https://example.org/sitemap.xml',?,?)",
                ("FULL_CRAWL" if status == "COMPLETED" else "DAILY_SYNC", status, total, processed),
            )
            db.executemany(
                "INSERT INTO crawl_pages(job_id,url,status,retry_count,updated_at) "
                "VALUES ('sample',?,'FAILED',3,'2026-01-01')",
                [(f"https://example.org/{n}",) for n in range(failures)],
            )
            db.commit()
        finally:
            db.close()

        response = client.get("/admin")
        assert response.status_code == 200
        job = getattr(response, "context")["jobs"][0]
        api = client.get("/api/v1/crawl/jobs/sample").json()["data"]
        assert job["failed_count"] == api["failed_count"] == failures
        page = BeautifulSoup(response.text, "html.parser")
        row = page.select_one("#sync tbody tr")
        assert row is not None and status in row.get_text()
        bar = row.select_one("progress")
        if attempted is None:
            assert bar is None
        else:
            assert f"{failures} failed" in row.get_text()
            assert bar is not None
            assert bar["value"] == str(attempted) and bar["max"] == str(total)
