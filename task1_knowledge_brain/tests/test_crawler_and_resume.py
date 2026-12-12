"""Tests for polite sitemap crawling, hierarchy extraction, robots.txt, and resumability."""

from __future__ import annotations

from collections import Counter
import httpx
import pytest

from app.config import Settings
from app.db.database import open_db
from app.db.vector_store import HybridVectorStore
from app.services.crawler import (
    CrawlerService,
    PoliteHttpFetcher,
    parse_article_html,
    parse_sitemap_xml,
)


SITEMAP_INDEX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://support.example.com/support/sitemap-articles.xml</loc></sitemap>
</sitemapindex>
"""

SITEMAP_ARTICLES_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://support.example.com/support/a1</loc><lastmod>2026-10-01</lastmod></url>
  <url><loc>https://support.example.com/support/a2</loc><lastmod>2026-10-01</lastmod></url>
  <url><loc>https://support.example.com/support/a3</loc><lastmod>2026-10-01</lastmod></url>
</urlset>
"""

ARTICLE_HTML_TEMPLATE = """
<html>
  <head><title>{title} | Support</title></head>
  <body>
    <nav class="breadcrumb">
      <a href="/">Home</a>
      <a href="/payments">Payments</a>
      <a href="/payments/stripe">Stripe Setup</a>
    </nav>
    <article>
      <h1>{title}</h1>
      <p>{body}</p>
      <img src="/images/screenshot1.png" width="600" height="400" />
      <img src="/images/logo.png" width="200" height="50" />
    </article>
  </body>
</html>
"""


def test_parse_sitemap_index_and_urlset() -> None:
    children, entries = parse_sitemap_xml(SITEMAP_INDEX_XML)
    assert children == ["https://support.example.com/support/sitemap-articles.xml"]
    assert entries == []

    children2, entries2 = parse_sitemap_xml(SITEMAP_ARTICLES_XML)
    assert children2 == []
    assert len(entries2) == 3
    assert entries2[0].url == "https://support.example.com/support/a1"
    assert entries2[0].lastmod == "2026-10-01"


def test_parse_article_html_hierarchy_and_fallback() -> None:
    html = ARTICLE_HTML_TEMPLATE.format(title="Connect Stripe", body="Go to Finance > Payment Settings.")
    parsed = parse_article_html(html, "https://support.example.com/support/a1")
    assert parsed.title == "Connect Stripe"
    assert parsed.category == "Payments"
    assert parsed.folder == "Stripe Setup"
    assert "Finance > Payment Settings." in parsed.clean_markdown
    assert parsed.image_urls == ["https://support.example.com/images/screenshot1.png"]

    no_crumbs_html = "<html><body><main><h1>Standalone Page</h1><p>Content here.</p></main></body></html>"
    parsed_fallback = parse_article_html(no_crumbs_html, "https://support.example.com/standalone")
    assert parsed_fallback.category == "Uncategorized"
    assert parsed_fallback.folder == "General"


async def test_polite_fetcher_retries_and_robots(test_settings: Settings) -> None:
    attempts: Counter[str] = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        attempts[url] += 1
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        if url.endswith("/flaky") and attempts[url] < 2:
            return httpx.Response(503, text="Busy")
        return httpx.Response(200, text="<html><body><h1>OK</h1></body></html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        fetcher = PoliteHttpFetcher(test_settings, client=client)
        text = await fetcher.fetch_text("https://support.example.com/flaky")
        assert "OK" in text
        assert attempts["https://support.example.com/flaky"] == 2

        with pytest.raises(PermissionError):
            await fetcher.fetch_text("https://support.example.com/private/secret")


async def test_partial_crawl_and_resume_skips_completed_pages(
    test_settings: Settings,
    vector_store: HybridVectorStore,
) -> None:
    fetch_counts: Counter[str] = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        fetch_counts[url] += 1
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if url.endswith("/sitemap.xml"):
            return httpx.Response(200, text=SITEMAP_INDEX_XML)
        if url.endswith("/sitemap-articles.xml"):
            return httpx.Response(200, text=SITEMAP_ARTICLES_XML)
        slug = url.rsplit("/", 1)[-1]
        html = ARTICLE_HTML_TEMPLATE.format(
            title=f"Article {slug}",
            body=f"Detailed help content for {slug}.",
        )
        return httpx.Response(200, text=html)

    crawler = CrawlerService(test_settings, vector_store)
    conn = await open_db(test_settings.db_path)
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            # Batch size is 2, total URLs is 3 -> stop after 1 batch leaves 1 PENDING
            paused_job = await crawler.run_full_crawl(
                conn,
                sitemap_url="https://support.example.com/support/sitemap.xml",
                http_client=client,
                stop_after_batches=1,
            )
            assert paused_job.status == "PAUSED"
            assert paused_job.total_urls == 3
            assert paused_job.processed_urls == 2
            assert fetch_counts["https://support.example.com/support/a1"] == 1
            assert fetch_counts["https://support.example.com/support/a2"] == 1
            assert fetch_counts["https://support.example.com/support/a3"] == 0

            # Resume same job -> must NOT re-fetch a1 or a2
            completed_job = await crawler.run_full_crawl(
                conn,
                resume_job_id=paused_job.id,
                http_client=client,
            )
            assert completed_job.status == "COMPLETED"
            assert completed_job.processed_urls == 3
            assert completed_job.added_count == 3
            assert fetch_counts["https://support.example.com/support/a1"] == 1
            assert fetch_counts["https://support.example.com/support/a2"] == 1
            assert fetch_counts["https://support.example.com/support/a3"] == 1
    finally:
        await conn.close()
