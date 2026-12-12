"""Tests for daily incremental sync, REMOVED purge, hybrid search, and API endpoints."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import open_db
from app.db.vector_store import HybridVectorStore
from app.main import create_app
from app.services.sync_scheduler import SyncService


SITEMAP_V1 = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://support.example.com/support/keep</loc><lastmod>2026-10-01</lastmod></url>
  <url><loc>https://support.example.com/support/update</loc><lastmod>2026-10-01</lastmod></url>
  <url><loc>https://support.example.com/support/remove</loc><lastmod>2026-10-01</lastmod></url>
</urlset>
"""

SITEMAP_V2 = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://support.example.com/support/keep</loc><lastmod>2026-10-01</lastmod></url>
  <url><loc>https://support.example.com/support/update</loc><lastmod>2026-10-02</lastmod></url>
  <url><loc>https://support.example.com/support/new</loc><lastmod>2026-10-02</lastmod></url>
</urlset>
"""


def _page(title: str, body: str) -> str:
    return (
        f"<html><body><nav class='breadcrumb'><a href='/'>Home</a>"
        f"<a href='/cat'>Settings</a><a href='/cat/fld'>General</a></nav>"
        f"<article><h1>{title}</h1><p>{body}</p></article></body></html>"
    )


async def test_incremental_sync_added_updated_unchanged_and_removed_purge(
    test_settings: Settings,
    vector_store: HybridVectorStore,
) -> None:
    phase = {"version": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if url.endswith("/sitemap.xml"):
            return httpx.Response(200, text=SITEMAP_V1 if phase["version"] == 1 else SITEMAP_V2)
        if url.endswith("/keep"):
            return httpx.Response(200, text=_page("Keep Guide", "Static billing settings info."))
        if url.endswith("/update"):
            body = "Old webhook url." if phase["version"] == 1 else "Updated Stripe webhook v2 endpoint."
            return httpx.Response(200, text=_page("Webhook Guide", body))
        if url.endswith("/remove"):
            return httpx.Response(200, text=_page("Legacy Feature", "Deprecated legacytokenxyz setting."))
        if url.endswith("/new"):
            return httpx.Response(200, text=_page("Custom CSS Guide", "Add brand styling in Design Settings."))
        return httpx.Response(404)

    sync = SyncService(test_settings, vector_store)
    conn = await open_db(test_settings.db_path)
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            diff1 = await sync.run_incremental_sync(conn, http_client=client)
            assert (diff1.added, diff1.updated, diff1.unchanged, diff1.removed) == (3, 0, 0, 0)

            hits_before = await vector_store.search(conn, "legacytokenxyz", top_k=5)
            assert any("Legacy Feature" in h.title for h in hits_before)

            # Move to v2 sitemap: keep=UNCHANGED, update=UPDATED, remove=REMOVED, new=ADDED
            phase["version"] = 2
            diff2 = await sync.run_incremental_sync(conn, http_client=client)
            assert (diff2.added, diff2.updated, diff2.unchanged, diff2.removed) == (1, 1, 1, 1)

            # Removed article must NOT appear in search or active chunks/FTS
            hits_after_remove = await vector_store.search(conn, "legacytokenxyz", top_k=5)
            assert not any("Legacy Feature" in h.title for h in hits_after_remove)

            fts_cur = await conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE content LIKE '%legacytokenxyz%'")
            fts_row = await fts_cur.fetchone()
            assert fts_row is not None and int(fts_row[0]) == 0

            hits_updated = await vector_store.search(conn, "Stripe webhook v2", top_k=5)
            assert any("Updated Stripe webhook v2 endpoint." in h.content for h in hits_updated)

            hits_new = await vector_store.search(conn, "Custom CSS Design Settings", top_k=5)
            assert any("Custom CSS Guide" in h.title for h in hits_new)
    finally:
        await conn.close()


def test_api_endpoints_and_brain_config_seed(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        health_resp = client.get("/api/v1/health")
        assert health_resp.status_code == 200
        body = health_resp.json()
        assert body["success"] is True
        assert body["data"]["service"] == "task1_knowledge_brain"
        assert body["data"]["active_articles"] == 0

        list_resp = client.get("/api/v1/articles")
        assert list_resp.status_code == 200
        assert list_resp.json()["data"] == []

        search_resp = client.post("/api/v1/search", json={"query": "stripe", "top_k": 3})
        assert search_resp.status_code == 200
        assert search_resp.json()["data"]["hits"] == []

        missing_resp = client.get("/api/v1/crawl/jobs/nonexistent-id")
        assert missing_resp.status_code == 404
        missing_body = missing_resp.json()
        assert missing_body["success"] is False
        assert missing_body["error"]["code"] == "NOT_FOUND"


async def test_brain_config_seeded(test_settings: Settings) -> None:
    conn = await open_db(test_settings.db_path)
    try:
        cur = await conn.execute("SELECT key, value FROM brain_config")
        rows = {str(r["key"]): str(r["value"]) for r in await cur.fetchall()}
        assert rows["company_name"] == "Brilliant Directories"
        assert "escalation_threshold" in rows
    finally:
        await conn.close()
