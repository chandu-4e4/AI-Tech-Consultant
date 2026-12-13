"""Polite, rate-limited, checkpointed sitemap crawler and HTML parser."""

from __future__ import annotations

import asyncio
import hashlib
import json
import ssl
import random
import re
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
import aiosqlite
import httpx
from bs4 import BeautifulSoup, Tag

from app.config import Settings
from app.db.database import utc_now_iso
from app.db.vector_store import ChunkInput, HybridVectorStore
from app.models.schemas import CrawlJobSummary
from app.services.vision import (
    VisionService,
    captioned_images_to_chunks,
    save_captioned_images,
)


@dataclass(frozen=True)
class SitemapEntry:
    """Single URL entry parsed from XML sitemap."""

    url: str
    lastmod: str | None


@dataclass(frozen=True)
class ParsedArticle:
    """Structured content extracted from a help center HTML page."""

    url: str
    title: str
    category: str
    folder: str
    raw_html: str
    clean_markdown: str
    content_hash: str
    image_urls: list[str]
    image_items: list[tuple[str, str]] = field(default_factory=list)


def deterministic_article_id(url: str) -> str:
    """Return a deterministic short hash ID for an article URL."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]


def validate_http_url(url: str) -> str:
    """Ensure URL uses http or https scheme."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid HTTP/HTTPS URL: {url}")
    return url.strip()


def parse_sitemap_xml(xml_text: str) -> tuple[list[str], list[SitemapEntry]]:
    """Parse XML sitemap into child sitemap URLs (if index) or SitemapEntry list."""
    root = ET.fromstring(xml_text)
    tag_lower = root.tag.lower()

    def _find_text(parent: ET.Element, local_name: str) -> str | None:
        for child in parent:
            if child.tag.lower().endswith(local_name):
                return child.text.strip() if child.text else None
        return None

    if tag_lower.endswith("sitemapindex"):
        child_sitemaps: list[str] = []
        for elem in root:
            if elem.tag.lower().endswith("sitemap"):
                loc = _find_text(elem, "loc")
                if loc:
                    child_sitemaps.append(loc)
        return child_sitemaps, []

    entries: list[SitemapEntry] = []
    for elem in root:
        if elem.tag.lower().endswith("url"):
            loc = _find_text(elem, "loc")
            if loc:
                lastmod = _find_text(elem, "lastmod")
                entries.append(SitemapEntry(url=loc, lastmod=lastmod))
    return [], entries


def extract_hierarchy_from_soup(soup: BeautifulSoup, url: str) -> tuple[str, str]:
    """Extract (category, folder) from breadcrumbs with safe fallbacks."""
    breadcrumb_selectors = [
        "nav.breadcrumb a",
        ".breadcrumb a",
        "[aria-label*='breadcrumb' i] a",
        ".breadcrumbs a",
        ".hc-breadcrumb a",
    ]
    crumbs: list[str] = []
    for selector in breadcrumb_selectors:
        found = soup.select(selector)
        if found:
            crumbs = [el.get_text(" ", strip=True) for el in found if el.get_text(strip=True)]
            break

    # Folder links identify the parent pair even when the current page is linked.
    for idx, link in enumerate(found):
        if idx and "/folders/" in str(link.get("href", "")):
            return found[idx - 1].get_text(" ", strip=True), link.get_text(" ", strip=True)
    # Drop generic home links
    filtered = [
        c for c in crumbs if not c.lower().endswith(" home") and c.lower() not in {"home", "support", "solution center", "help center", "knowledge base"}
    ]
    if len(filtered) >= 2:
        return filtered[0], filtered[1]
    if len(filtered) == 1:
        return filtered[0], "General"

    # URL path fallback
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) >= 3 and parts[0].lower() in {"support", "solutions", "hc"}:
        return parts[1].replace("-", " ").title(), parts[2].replace("-", " ").title()
    return "Uncategorized", "General"


def _html_to_markdown(body_el: Tag) -> str:
    """Convert article body HTML into clean, readable Markdown text."""
    lines: list[str] = []
    for elem in body_el.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote"], recursive=True):
        # Skip nested paragraphs inside list items to avoid duplicates
        if elem.name == "p" and elem.find_parent("li") is not None:
            continue
        text = elem.get_text(" ", strip=True)
        if not text:
            continue
        if elem.name == "h1":
            lines.append(f"# {text}")
        elif elem.name == "h2":
            lines.append(f"## {text}")
        elif elem.name in {"h3", "h4"}:
            lines.append(f"### {text}")
        elif elem.name == "li":
            lines.append(f"- {text}")
        elif elem.name == "pre":
            lines.append(f"```\n{text}\n```")
        elif elem.name == "blockquote":
            lines.append(f"> {text}")
        else:
            lines.append(text)

    if not lines:
        fallback = body_el.get_text("\n", strip=True)
        return re.sub(r"\n{3,}", "\n\n", fallback)
    return "\n\n".join(lines)


def _extract_content_images(body_el: Tag, base_url: str) -> list[tuple[str, str]]:
    """Extract deduplicated (image_url, alt_text) pairs while skipping icons/logos/tracking pixels."""
    seen: set[str] = set()
    items: list[tuple[str, str]] = []
    decorative = re.compile(
        r"countdown|marketplacebanner|(?:^|[^a-z0-9])(?:logo|avatar|icons?|favicon|spinner|pixel|badge|"
        r"ads?|advertisements?|banners?|promos?|promotional|holiday.sale|tracking|decorative)(?:[^a-z0-9]|$)", re.I
    )

    for img in body_el.find_all("img"):
        raw_src = img.get("data-src") or img.get("src")
        src_val = raw_src[0] if isinstance(raw_src, list) else raw_src
        src = (src_val or "").strip()
        if not src or src.startswith("data:"):
            continue
        resolved = urljoin(base_url, src)
        if urlparse(resolved).scheme not in {"http", "https"} or resolved.endswith("/hit"):
            continue
        labels = " ".join(str(p.get("class", "")) for p in [img, *img.parents])
        name = urlparse(resolved).path
        description = f"{name} {img.get('alt', '')}"
        if decorative.search(labels) or (
            decorative.search(description) and not re.search(r"screenshot|screen.shot|settings", description, re.I)
        ):
            continue

        width_str = str(img.get("width") or "").strip().rstrip("px")
        height_str = str(img.get("height") or "").strip().rstrip("px")
        if width_str.isdigit() and int(width_str) < 48:
            continue
        if height_str.isdigit() and int(height_str) < 48:
            continue

        raw_alt = img.get("alt")
        alt_val = raw_alt[0] if isinstance(raw_alt, list) else raw_alt
        alt_text = (alt_val or "").strip()

        if resolved not in seen:
            seen.add(resolved)
            items.append((resolved, alt_text))
    return items


def parse_article_html(html: str, url: str) -> ParsedArticle:
    """Parse raw HTML into a cleaned ParsedArticle with 3-level hierarchy."""
    soup = BeautifulSoup(html, "lxml")
    category, folder = extract_hierarchy_from_soup(soup, url)

    title_el = soup.select_one("h1") or soup.select_one("title")
    title = title_el.get_text(" ", strip=True) if title_el else url
    if " | " in title and soup.select_one("h1") is None:
        title = title.split(" | ")[0].strip()

    for noise in soup.select("script, style, noscript, nav, footer, header, .article-footer-content, .breadcrumb, aside, .promos-container"):
        noise.decompose()

    body_el = (
        soup.select_one(".article-description, .article-body, .solution-article-content, .fr-view")
        or soup.select_one("article")
        or soup.select_one(".solution-article")
        or soup.select_one("main")
        or soup.body
        or soup
    )
    assert isinstance(body_el, Tag)

    image_items = _extract_content_images(body_el, url)
    image_urls = [item[0] for item in image_items]
    clean_markdown = _html_to_markdown(body_el)
    content_hash = hashlib.sha256(f"{title}\n{category}\n{folder}\n{clean_markdown}".encode("utf-8")).hexdigest()

    return ParsedArticle(
        url=url,
        title=title,
        category=category,
        folder=folder,
        raw_html=html,
        clean_markdown=clean_markdown,
        content_hash=content_hash,
        image_urls=image_urls,
        image_items=image_items,
    )


def chunk_markdown(
    article_id: str,
    parsed: ParsedArticle,
    max_chars: int = 900,
    overlap_chars: int = 150,
) -> list[ChunkInput]:
    """Split article markdown into overlapping retrieval chunks."""
    text = parsed.clean_markdown.strip()
    if not text:
        text = parsed.title

    if max_chars <= 0 or overlap_chars < 0:
        raise ValueError("Invalid chunk size or overlap")
    overlap = min(overlap_chars, max_chars // 2)
    chunks_text: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            boundary = text.rfind("\n\n", start + max_chars * 3 // 4, end)
            if boundary > start + overlap:
                end = boundary
        chunks_text.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap

    return [
        ChunkInput(
            chunk_id=f"{article_id}:txt:{idx}",
            source_kind="ARTICLE_TEXT",
            article_id=article_id,
            expert_knowledge_id=None,
            chunk_index=idx,
            title=parsed.title,
            url=parsed.url,
            category=parsed.category,
            folder=parsed.folder,
            content=chunk_body,
            image_urls=[],
        )
        for idx, chunk_body in enumerate(chunks_text)
    ]


class PoliteHttpFetcher:
    """Async HTTP client enforcing robots.txt, per-host rate delay, and exponential backoff."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=settings.crawl_timeout_seconds,
            verify=ssl.create_default_context(),
            follow_redirects=False,
            headers={"User-Agent": settings.crawl_user_agent},
        )
        self._semaphore = asyncio.Semaphore(settings.crawl_max_concurrency)
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._last_request_at: dict[str, float] = {}
        self._robots_errors: dict[str, str] = {}
        self.skipped_images = 0
        self.image_cache: dict[str, tuple[bytes, str | None]] = {}
        self._robots_cache: dict[str, RobotFileParser] = {}

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _get_host_lock(self, host: str) -> asyncio.Lock:
        lock = self._host_locks.get(host)
        if lock is None:
            lock = asyncio.Lock()
            self._host_locks[host] = lock
        return lock

    async def _respect_rate_limit(self, host: str) -> None:
        delay = self._settings.crawl_delay_seconds
        if delay <= 0:
            return
        async with self._get_host_lock(host):
            now = time.monotonic()
            last = self._last_request_at.get(host, 0.0)
            wait = delay - (now - last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_at[host] = time.monotonic()

    async def is_allowed_by_robots(self, url: str) -> bool:
        """Check robots.txt for the target host (caches per scheme+netloc)."""
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self._robots_errors:
            raise PermissionError(self._robots_errors[origin])
        rp = self._robots_cache.get(origin)
        if rp is None:
            rp = RobotFileParser()
            robots_url = f"{origin}/robots.txt"
            try:
                resp = await self.fetch_text(robots_url, check_robots=False, max_retries=1)
                if resp.lstrip().startswith("<"):
                    raise ValueError("Unexpected HTML")
                rp.parse(resp.splitlines())
            except (httpx.HTTPError, ValueError) as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                if status in {404, 410}:
                    rp.parse([])
                elif status in {401, 403}:
                    rp.parse(["User-agent: *", "Disallow: /"])
                else:
                    message = f"robots.txt unavailable for {origin} ({status or type(exc).__name__})"
                    self._robots_errors[origin] = message
                    raise PermissionError(message) from exc
            self._robots_cache[origin] = rp
        return rp.can_fetch(self._settings.crawl_user_agent, url)

    async def allowed_images(self, page: ParsedArticle) -> ParsedArticle:
        """Skip explicit denials, but propagate unavailable permissions for safe retry."""
        allowed = []
        for src, alt in page.image_items:
            if await self.is_allowed_by_robots(src):
                allowed.append((src, alt))
            else:
                self.skipped_images += 1
        return replace(page, image_items=allowed, image_urls=[src for src, _ in allowed])

    async def fetch_text(self, url: str, check_robots: bool = True, max_retries: int = 3) -> str:
        """Fetch text content politely with retries + jitter on 429/5xx."""
        validate_http_url(url)
        if check_robots:
            allowed = await self.is_allowed_by_robots(url)
            if not allowed:
                raise PermissionError(f"Blocked by robots.txt: {url}")

        host = urlparse(url).netloc
        last_exc: Exception | None = None

        for attempt in range(max_retries):
            async with self._semaphore:
                await self._respect_rate_limit(host)
                try:
                    resp = await self._client.get(url, follow_redirects=False)
                    if resp.status_code in {429, 500, 502, 503, 504}:
                        raise httpx.HTTPStatusError(
                            f"Transient HTTP {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                    resp.raise_for_status()
                    return resp.text
                except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                    last_exc = exc
                    is_http_4xx = (
                        isinstance(exc, httpx.HTTPStatusError)
                        and exc.response.status_code not in {429, 500, 502, 503, 504}
                    )
                    if is_http_4xx or attempt == max_retries - 1:
                        break
                    backoff = (0.5 * (2**attempt)) + random.uniform(0.05, 0.25)
                    await asyncio.sleep(backoff)

        assert last_exc is not None
        raise last_exc

    async def fetch_bytes(
        self, url: str, check_robots: bool = True, max_retries: int = 3
    ) -> tuple[bytes, str | None]:
        """Fetch binary content (such as article screenshots) politely."""
        if url in self.image_cache:
            return self.image_cache.pop(url)
        validate_http_url(url)
        if check_robots:
            allowed = await self.is_allowed_by_robots(url)
            if not allowed:
                raise PermissionError(f"Blocked by robots.txt: {url}")

        host = urlparse(url).netloc
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            async with self._semaphore:
                await self._respect_rate_limit(host)
                try:
                    resp = await self._client.get(url, follow_redirects=False)
                    if resp.status_code in {429, 500, 502, 503, 504}:
                        raise httpx.HTTPStatusError(
                            f"Transient HTTP {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                    resp.raise_for_status()
                    return resp.content, resp.headers.get("content-type")
                except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                    last_exc = exc
                    is_http_4xx = (
                        isinstance(exc, httpx.HTTPStatusError)
                        and exc.response.status_code not in {429, 500, 502, 503, 504}
                    )
                    if is_http_4xx or attempt == max_retries - 1:
                        break
                    backoff = (0.5 * (2**attempt)) + random.uniform(0.05, 0.25)
                    await asyncio.sleep(backoff)

        assert last_exc is not None
        raise last_exc


class CrawlerService:
    """Orchestrates polite, resumable crawls and stores articles + chunks in SQLite."""

    def __init__(
        self,
        settings: Settings,
        vector_store: HybridVectorStore,
        vision_service: VisionService | None = None,
    ) -> None:
        self._settings = settings
        self._vector_store = vector_store
        self._vision_service = vision_service

    async def collect_sitemap_entries(
        self,
        fetcher: PoliteHttpFetcher,
        sitemap_url: str,
        max_depth: int = 3,
    ) -> list[SitemapEntry]:
        """Recursively resolve sitemapindex and urlset XML documents."""
        if max_depth <= 0:
            raise ValueError("Incomplete sitemap index")
        xml_text = await fetcher.fetch_text(sitemap_url)
        child_sitemaps, entries = parse_sitemap_xml(xml_text)
        all_entries = list(entries)
        for child_url in child_sitemaps:
            child_entries = await self.collect_sitemap_entries(fetcher, child_url, max_depth=max_depth - 1)
            all_entries.extend(child_entries)
        # Deduplicate keeping last entry
        dedup: dict[str, SitemapEntry] = {e.url: e for e in all_entries}
        # Only narrow a known structured collection. Keep arbitrary documentation paths.
        roots = {url.split("/solutions/articles/")[0] + "/solutions"
                 for url in dedup if "/solutions/articles/" in url}
        eligible = [entry for url, entry in dedup.items()
                if not any(url.rstrip("/") in {root, root.removesuffix("/solutions") + "/home"}
                           or (url.startswith(root + "/") and not url.startswith(root + "/articles/"))
                           for root in roots)]
        return sorted(eligible, key=lambda e: "/articles/" not in urlparse(e.url).path)

    async def upsert_parsed_article(
        self,
        conn: aiosqlite.Connection,
        parsed: ParsedArticle,
        sitemap_lastmod: str | None,
        source_type: str = "SITEMAP",
        fetcher: PoliteHttpFetcher | None = None,
    ) -> tuple[str, bool]:
        """Insert or update an article and refresh its vector + FTS5 chunks. Returns (article_id, was_added)."""
        article_id = deterministic_article_id(parsed.url)
        now = utc_now_iso()

        cur = await conn.execute("SELECT id, content_hash, status, source_type FROM articles WHERE id = ?", (article_id,))
        existing = await cur.fetchone()
        if existing and existing["source_type"] != source_type:
            raise ValueError("Article source conflict")
        was_added = existing is None

        if existing is None:
            await conn.execute(
                """
                INSERT INTO articles (
                    id, url, source_type, title, category, folder, raw_html,
                    clean_markdown, content_hash, sitemap_lastmod, status, created_at, updated_at, removed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, NULL)
                """,
                (
                    article_id,
                    parsed.url,
                    source_type,
                    parsed.title,
                    parsed.category,
                    parsed.folder,
                    parsed.raw_html,
                    parsed.clean_markdown,
                    parsed.content_hash,
                    sitemap_lastmod,
                    now,
                    now,
                ),
            )
        else:
            await conn.execute(
                """
                UPDATE articles
                SET title = ?, category = ?, folder = ?, raw_html = ?,
                    clean_markdown = ?, content_hash = ?, sitemap_lastmod = ?,
                    status = 'ACTIVE', updated_at = ?, removed_at = NULL
                WHERE id = ?
                """,
                (
                    parsed.title,
                    parsed.category,
                    parsed.folder,
                    parsed.raw_html,
                    parsed.clean_markdown,
                    parsed.content_hash,
                    sitemap_lastmod,
                    now,
                    article_id,
                ),
            )

        chunks = chunk_markdown(article_id, parsed)
        captioned_imgs = []
        if self._vision_service is not None and fetcher is not None and parsed.image_items:
            captioned_imgs = await self._vision_service.process_article_images(
                conn,
                article_id=article_id,
                article_title=parsed.title,
                category=parsed.category,
                folder=parsed.folder,
                image_items=parsed.image_items,
                fetch_bytes_fn=fetcher.fetch_bytes,
            )

        if self._vision_service is not None and fetcher is not None:
            await save_captioned_images(conn, article_id, captioned_imgs)
            chunks.extend(
                captioned_images_to_chunks(
                    article_id,
                    parsed.title,
                    parsed.url,
                    parsed.category,
                    parsed.folder,
                    captioned_imgs,
                )
            )
        else:
            await conn.execute("DELETE FROM article_images WHERE article_id = ?", (article_id,))
            for img_url, alt_text in parsed.image_items or [(u, "") for u in parsed.image_urls]:
                img_id = str(uuid.uuid4())
                img_hash = hashlib.sha256(img_url.encode("utf-8")).hexdigest()
                await conn.execute(
                    """
                    INSERT INTO article_images (
                        id, article_id, image_url, image_hash, local_path,
                        alt_text, caption_json, prompt_version, status, created_at
                    ) VALUES (?, ?, ?, ?, '', ?, '{}', 'uncaptioned', 'ACTIVE', ?)
                    """,
                    (img_id, article_id, img_url, img_hash, alt_text, now),
                )

        await self._vector_store.replace_article_chunks(conn, article_id, chunks)
        return article_id, was_added

    async def get_job_summary(self, conn: aiosqlite.Connection, job_id: str) -> CrawlJobSummary | None:
        """Load a CrawlJobSummary from SQLite."""
        cur = await conn.execute("SELECT * FROM crawl_jobs WHERE id = ?", (job_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        fail_cur = await conn.execute(
            "SELECT COUNT(*) AS cnt FROM crawl_pages WHERE job_id = ? AND status = 'FAILED'",
            (job_id,),
        )
        fail_row = await fail_cur.fetchone()
        failed_count = int(fail_row["cnt"]) if fail_row else 0
        return CrawlJobSummary(
            id=str(row["id"]),
            sitemap_url=str(row["sitemap_url"]),
            job_type=row["job_type"],
            status=row["status"],
            total_urls=int(row["total_urls"]),
            processed_urls=int(row["processed_urls"]),
            added_count=int(row["added_count"]),
            updated_count=int(row["updated_count"]),
            removed_count=int(row["removed_count"]),
            failed_count=failed_count,
            skipped_images=int(row["skipped_images"]),
            error_message=row["error_message"],
            started_at=str(row["started_at"]),
            finished_at=row["finished_at"],
        )

    async def run_full_crawl(
        self,
        conn: aiosqlite.Connection,
        sitemap_url: str | None = None,
        resume_job_id: str | None = None,
        max_pages: int | None = None,
        http_client: httpx.AsyncClient | None = None,
        stop_after_batches: int | None = None,
    ) -> CrawlJobSummary:
        """Run or resume a checkpointed polite crawl over the sitemap."""
        target_sitemap = validate_http_url(sitemap_url or self._settings.kb_sitemap_url)
        fetcher = PoliteHttpFetcher(self._settings, client=http_client)
        now = utc_now_iso()

        try:
            if resume_job_id:
                existing = await self.get_job_summary(conn, resume_job_id)
                if existing is None or existing.job_type != "FULL_CRAWL":
                    raise ValueError(f"Crawl job not found: {resume_job_id}")
                job_id = resume_job_id
                await conn.execute(
                    "UPDATE crawl_pages SET status='PENDING' WHERE job_id=? AND status IN ('FAILED','FETCHED')",
                    (job_id,),
                )
                await conn.execute(
                    "UPDATE crawl_jobs SET status = 'RUNNING', finished_at = NULL, error_message = NULL WHERE id = ?",
                    (job_id,),
                )
                await conn.commit()
            else:
                job_id = str(uuid.uuid4())
                entries = await self.collect_sitemap_entries(fetcher, target_sitemap)
                if max_pages is not None:
                    entries = entries[:max_pages]

                await conn.execute(
                    """
                    INSERT INTO crawl_jobs (
                        id, sitemap_url, job_type, status, total_urls,
                        processed_urls, added_count, updated_count, removed_count, started_at
                    ) VALUES (?, ?, 'FULL_CRAWL', 'RUNNING', ?, 0, 0, 0, 0, ?)
                    """,
                    (job_id, target_sitemap, len(entries), now),
                )
                for entry in entries:
                    await conn.execute(
                        """
                        INSERT INTO crawl_pages (job_id, url, lastmod, status, retry_count, updated_at)
                        VALUES (?, ?, ?, 'PENDING', 0, ?)
                        """,
                        (job_id, entry.url, entry.lastmod, now),
                    )
                await conn.commit()

            batch_size = self._settings.crawl_batch_size
            batches_done = 0

            while True:
                if stop_after_batches is not None and batches_done >= stop_after_batches:
                    await conn.execute(
                        "UPDATE crawl_jobs SET status = 'PAUSED' WHERE id = ?",
                        (job_id,),
                    )
                    await conn.commit()
                    break

                cur = await conn.execute(
                    """
                    SELECT id, url, lastmod, retry_count
                    FROM crawl_pages
                    WHERE job_id = ? AND status = 'PENDING'
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (job_id, batch_size),
                )
                batch_rows = await cur.fetchall()
                if not batch_rows:
                    await conn.execute(
                        """
                        UPDATE crawl_jobs
                        SET status = CASE WHEN EXISTS (
                            SELECT 1 FROM crawl_pages WHERE job_id=crawl_jobs.id AND status='FAILED'
                        ) THEN 'FAILED' ELSE 'COMPLETED' END,
                        error_message = (SELECT last_error FROM crawl_pages
                            WHERE job_id=crawl_jobs.id AND status='FAILED' LIMIT 1), finished_at = ?
                        WHERE id = ?
                        """,
                        (utc_now_iso(), job_id),
                    )
                    await conn.commit()
                    break

                added_delta = 0
                updated_delta = 0
                processed_delta = 0

                await conn.execute("BEGIN")
                for row in batch_rows:
                    page_id = int(row["id"])
                    page_url = str(row["url"])
                    lastmod = row["lastmod"]
                    await conn.execute("SAVEPOINT crawl_page")
                    try:
                        html = await fetcher.fetch_text(page_url)
                        await conn.execute(
                            "UPDATE crawl_pages SET status = 'FETCHED', updated_at = ? WHERE id = ?",
                            (utc_now_iso(), page_id),
                        )
                        parsed = parse_article_html(html, page_url)
                        if self._vision_service:
                            parsed = await fetcher.allowed_images(parsed)
                        _, was_added = await self.upsert_parsed_article(
                            conn, parsed, lastmod, fetcher=fetcher
                        )
                        await conn.execute(
                            "UPDATE crawl_pages SET status = 'PROCESSED', last_error = NULL, updated_at = ? WHERE id = ?",
                            (utc_now_iso(), page_id),
                        )
                        await conn.execute("RELEASE crawl_page")
                        processed_delta += 1
                        if was_added:
                            added_delta += 1
                        else:
                            updated_delta += 1
                    except Exception as exc:
                        await conn.execute("ROLLBACK TO crawl_page")
                        await conn.execute("RELEASE crawl_page")
                        await conn.execute(
                            """
                            UPDATE crawl_pages
                            SET status = 'FAILED', retry_count = retry_count + 1,
                                last_error = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (str(exc)[:500], utc_now_iso(), page_id),
                        )

                await conn.execute(
                    """
                    UPDATE crawl_jobs
                    SET processed_urls = processed_urls + ?,
                        added_count = added_count + ?,
                        updated_count = updated_count + ?, skipped_images = skipped_images + ?
                    WHERE id = ?
                    """,
                    (processed_delta, added_delta, updated_delta, fetcher.skipped_images, job_id),
                )
                await conn.commit()
                fetcher.skipped_images = 0
                batches_done += 1

            summary = await self.get_job_summary(conn, job_id)
            assert summary is not None
            return summary
        finally:
            await fetcher.close()
