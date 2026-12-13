"""Regression tests for the Phase 2 validation amendment."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import open_db
from app.db.vector_store import HybridVectorStore
from app.main import create_app
from app.models.schemas import CitationItem
from app.routes.ui import safe_markdown
from app.services.crawler import (
    CrawlerService, PoliteHttpFetcher, chunk_markdown, parse_article_html,
)
from app.services.llm_router import ClaudeRouter
from app.services.sync_scheduler import SyncService
from app.services.vision import VisionService
from evals.run_evals import citation_counts, evaluate_model

BASE = "https://support.example.com/support"
ARTICLE = BASE + "/solutions/articles/123-billing"
BODY = """
<div class="breadcrumb"><a>Portal home</a><a>Accounts</a>
<a href="/solutions/folders/1">Billing</a><a href="/solutions/articles/123-billing">Plans</a></div>
<h1>Plans</h1><div class="article-body"><p>Manage recurring invoices.</p>
<img src="/logo.png"><img src="/countdown.gif"><img src="/holiday-banner.png">
<div class="advertisement"><img src="/offer.png"></div>
<img src="/billing.png" alt="Billing screen"></div>
<div class="article-footer-content"><img src="/unrelated.jpg"></div>"""


def sitemap(*urls: str) -> str:
    return "<urlset>" + "".join(
        f"<url><loc>{url}</loc><lastmod>2026-01-01</lastmod></url>" for url in urls
    ) + "</urlset>"


def test_hierarchy_and_image_selection() -> None:
    page = parse_article_html(BODY, ARTICLE)
    assert (page.category, page.folder) == ("Accounts", "Billing")
    assert page.image_urls == ["https://support.example.com/billing.png"]


@pytest.mark.parametrize("overlap", [0, 7, 50, 500])
def test_chunk_limits_and_reconstruction(overlap: int) -> None:
    page = parse_article_html("<p>Start</p><p>" + "1234567890" * 200 + "</p>", ARTICLE)
    chunks = chunk_markdown("id", page, 50, overlap)
    assert all(0 < len(c.content) <= 50 and not c.image_urls for c in chunks)
    assert chunks[0].content + "".join(c.content[min(overlap, 25):] for c in chunks[1:]) == page.clean_markdown
    with pytest.raises(ValueError):
        chunk_markdown("id", page, 0, 0)


@pytest.mark.parametrize("status", [404, 410, 401, 403, 503, 429, 0])
async def test_permissions(test_settings: Settings, status: int) -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if not status:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(status)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        fetcher = PoliteHttpFetcher(test_settings, client)
        for _ in range(2):
            if status in {404, 410}:
                assert await fetcher.is_allowed_by_robots(ARTICLE)
            else:
                with pytest.raises(PermissionError):
                    await fetcher.fetch_bytes(ARTICLE)
        assert calls == ["/robots.txt"]


async def test_filter_bounded_failure_and_resume(test_settings: Settings, vector_store: HybridVectorStore) -> None:
    visited: list[str] = []
    good = ARTICLE + "-other"
    repaired = False

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path.endswith(".xml"):
            return httpx.Response(200, text=sitemap(BASE+"/home", BASE+"/solutions", BASE+"/solutions/123",
                                                   BASE+"/solutions/folders/4", ARTICLE, good))
        visited.append(str(req.url))
        if not repaired and str(req.url) == ARTICLE:
            return httpx.Response(404)
        return httpx.Response(200, text=BODY)

    db = await open_db(test_settings.db_path)
    try:
        crawler = CrawlerService(test_settings, vector_store)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            job = await crawler.run_full_crawl(db, http_client=client)
            assert (job.status, job.processed_urls, job.failed_count) == ("FAILED", 1, 1)
            assert "404" in str(job.error_message)
            repaired = True
            result = await crawler.run_full_crawl(db, resume_job_id=job.id, http_client=client)
            assert (result.status, result.processed_urls, result.failed_count) == ("COMPLETED", 2, 0)
            assert visited == [ARTICLE, good, ARTICLE]
    finally:
        await db.close()


async def test_screenshot_changes(test_settings: Settings, vector_store: HybridVectorStore) -> None:
    body = BODY
    image = b"first"

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /denied.png")
        if req.url.path.endswith(".xml"):
            return httpx.Response(200, text=sitemap(ARTICLE))
        if req.url.path.endswith(".png"):
            return httpx.Response(200 if image else 403, content=image, headers={"content-type": "image/png"})
        return httpx.Response(200, text=body)

    db = await open_db(test_settings.db_path)
    try:
        vision = VisionService(test_settings, ClaudeRouter(test_settings))
        service = SyncService(test_settings, vector_store, vision)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async def sync() -> tuple[int, int, int, int]:
                result = await service.run_incremental_sync(db, http_client=client)
                return result.added, result.updated, result.unchanged, result.failed

            assert await sync() == (1, 0, 0, 0)
            assert await sync() == (0, 0, 1, 0)
            from app.db.vector_store import DeterministicHashEmbedder
            live = HybridVectorStore(DeterministicHashEmbedder(), live=True)
            assert not await live.search(db, "screen")
            assert await vector_store.search(db, "screen")
            image = b"second"
            assert await sync() == (0, 1, 0, 0)
            image = b""
            assert await sync() == (0, 0, 0, 1)
            assert await (await db.execute("SELECT 1 FROM article_images")).fetchone() is not None
            body = BODY.replace('src="/billing.png"', 'src=""')
            assert await sync() == (0, 1, 0, 0)
            assert not await (await db.execute("SELECT * FROM article_chunks WHERE source_kind='IMAGE_CAPTION'")).fetchall()
            body = BODY.replace("/billing.png", "/denied.png")
            denied = await service.run_incremental_sync(db, http_client=client)
            assert denied.skipped_images == 1 and denied.failed == 0
            body, image = BODY, b"third"
            assert await sync() == (0, 1, 0, 0)
    finally:
        await db.close()


def test_markdown_is_safe() -> None:
    html = str(safe_markdown("**Hello**\n- <script>alert(1)</script>\n[evil](javascript:alert(1))"))
    assert "<strong>Hello</strong>" in html and "<li>" in html
    assert "<script" not in html and "href=" not in html


def test_mode_ranking_and_removal(test_settings: Settings) -> None:
    with TestClient(create_app(test_settings)) as client:
        assert "OFFLINE MOCK MODE" in client.get("/").text
        for title, content in [("Email Forwarders", "Forward email messages."),
                               ("Email Accounts", "Create domain email accounts here.")]:
            doc = client.post("/api/v1/documents", json={"title": title, "content": content}).json()["data"]
        response = client.post("/api/v1/ask", json={"question": "Email Accounts"})
        assert response.headers["X-Model-Mode"] == "OFFLINE MOCK MODE"
        data = response.json()["data"]
        assert data["model_used"] == "OFFLINE MOCK MODE"
        assert [c["title"] for c in data["citations"]] == ["Email Accounts"]
        metrics = client.get("/api/v1/metrics").json()["data"]
        assert metrics["total_cost_usd"] == metrics["total_cost_inr"] == 0
        assert metrics["breakdown"][0]["execution_mode"] == "OFFLINE MOCK MODE"
        assert metrics["breakdown"][0]["model"] == "OFFLINE MOCK MODE"
        path = "/api/v1/documents/" + doc["id"]
        assert client.delete(path).status_code == 200
        assert client.delete(path).status_code == 404
        assert not client.post("/api/v1/search", json={"query": "domain accounts"}).json()["data"]["hits"]
        assert client.post("/api/v1/search", json={"query": "forwarders"}).json()["data"]["hits"]


async def test_eval_isolation_and_scoring(test_settings: Settings) -> None:
    db = await open_db(test_settings.db_path)
    try:
        await db.execute("INSERT INTO llm_telemetry VALUES ('old','ask','old-model','p','v1',1,2,9,765,4,1,'now','LIVE')")
        await db.commit()
    finally:
        await db.close()
    report = await evaluate_model("old-model", [
        {"id": "x", "kind": "unknown", "question": "Hidden access code?", "expect_answered": False}
    ], test_settings)
    assert report["total_cost_usd"] == 0 and report["cases"][0]["open_escalation"]
    source = CitationItem(chunk_id="x", source_kind="ARTICLE_TEXT", title="Title",
                          category="Docs", folder="FAQ", snippet="billing")
    assert citation_counts([source], ["billing", "invoice"], False) == (1, 1)
    assert citation_counts([source], ["billing"], True) == (0, 0)


async def test_wrong_source_fails_despite_matching_answer(test_settings: Settings) -> None:
    case = {"id": "mismatch", "kind": "text", "question": "Connect Stripe Gateway",
            "expect_answered": True, "expected_keywords": ["Stripe"], "fixture_source": "Unrelated"}
    report = await evaluate_model("mock", [case], test_settings, seed_offline_fixture=True)
    assert report["answer_keyword_accuracy_pct"] == 100
    assert report["fixture_source_precision_pct"] == report["fixture_source_recall_pct"] == 0
    assert report["passed"] == 0
