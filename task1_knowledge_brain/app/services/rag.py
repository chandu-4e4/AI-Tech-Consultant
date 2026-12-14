"""Grounded RAG synthesis, custom document ingestion, and honest unknown escalation."""

from __future__ import annotations

import hashlib
import json
import re
import aiosqlite

from app.config import Settings
from app.db.database import utc_now_iso
from app.db.vector_store import HybridVectorStore, action_support, supports_request, topic_terms
from app.models.schemas import (
    ArticleSummary,
    AskRequest,
    AskResponseData,
    CitationItem,
    CustomDocumentRequest,
    QueryRewriteOutput,
    RagSynthesisOutput,
    SearchHit,
)
from app.services.crawler import ParsedArticle, chunk_markdown, deterministic_article_id
from app.services.escalation import EscalationService
from app.services.llm_router import ClaudeRouter
from app.services.prompt_loader import load_prompt


def _lexical_overlap(query: str, hits: list[SearchHit]) -> float:
    q_tokens = topic_terms(query)
    if not q_tokens or not hits:
        return 0.0
    best = 0.0
    for h in hits[:3]:
        h_tokens = topic_terms(h.content)
        overlap = len(q_tokens & h_tokens) / len(q_tokens)
        if overlap > best:
            best = overlap
    return best


def _strong_evidence(question: str, cited: list[SearchHit], ranked: list[SearchHit]) -> bool:
    """Reserve HIGH for broad support in the cited body and a clear source lead."""
    terms = topic_terms(question)
    if not terms or not cited:
        return False
    lead = cited[0]
    if not terms <= topic_terms(lead.content):
        return False
    source = lead.article_id or lead.chunk_id
    return not any(
        (hit.article_id or hit.chunk_id) != source and hit.score >= lead.score * 0.90
        for hit in ranked
    )


def _supports(question: str, hit: SearchHit) -> bool:
    body = hit.content
    if hit.source_kind == "IMAGE_CAPTION" and body.startswith("[Screenshot in "):
        body = body.partition("\n")[2]
    return supports_request(question, "" if hit.source_kind == "IMAGE_CAPTION" else hit.title, body)


def _source_excerpt(question: str, markdown: str, chunk: str) -> tuple[int, str]:
    """Select complete source sections; prefer instructions over introductions."""
    sections = re.split(r"(?m)(?=^#{2,6}\s)", markdown)
    terms = topic_terms(question)
    candidates: list[tuple[tuple[int, int], str]] = []
    for section in sections:
        blocks = [part.strip() for part in re.split(r"\n\s*\n", section) if part.strip()]
        blocks = [part for part in blocks if not part.startswith(("# ", "Link: "))]
        if not blocks:
            continue
        heading = blocks[0] if blocks[0].startswith("#") else ""
        # Keep the excerpt tied to the retrieved chunk. Prefer whole sections
        # and retain adjacent documented steps when the chunk overlaps them.
        shared = any(block in chunk for block in blocks)
        excerpt = "\n\n".join(blocks)
        coverage = len(terms & topic_terms(excerpt))
        if not shared or not coverage:
            continue
        if len(excerpt) > 1800:
            # Long sections can mix prerequisites, procedures and troubleshooting.
            # Keep only complete blocks from this chunk in the partial excerpt.
            indices = [index for index, block in enumerate(blocks) if block in chunk]
            retained: list[str] = []
            for position, index in enumerate(indices):
                if position and index != indices[position - 1] + 1:
                    retained.append("[…]")
                retained.append(blocks[index])
            excerpt = "\n\n".join(retained)
        if excerpt and len(excerpt) <= 1800:
            steps = re.findall(r"(?m)^(?:[-*]|\d+[.)])\s+.+$", excerpt)
            direct_action = action_support(question, excerpt)
            procedure_rank = 2 if steps and (
                (heading in excerpt and action_support(question, heading))
                or any(action_support(question, step) for step in steps)
            ) else int(direct_action)
            candidates.append(((procedure_rank, coverage), excerpt))
    if not candidates:
        return 0, ""
    rank, excerpt = max(candidates, key=lambda item: item[0])
    return rank[0], excerpt


class RagService:
    """Handles custom docs ingestion and grounded Q&A with citations + escalation."""

    def __init__(
        self,
        settings: Settings,
        vector_store: HybridVectorStore,
        router: ClaudeRouter,
        escalation_service: EscalationService,
    ) -> None:
        self._settings = settings
        self._vector_store = vector_store
        self._router = router
        self._escalations = escalation_service

    async def get_brain_config(self, conn: aiosqlite.Connection) -> dict[str, str]:
        """Load current business soul configuration."""
        cur = await conn.execute("SELECT key, value FROM brain_config")
        return {str(r["key"]): str(r["value"]) for r in await cur.fetchall()}

    async def deactivate_document(self, conn: aiosqlite.Connection, article_id: str) -> bool:
        """Keep the original document for audit while removing all searchable data."""
        now = utc_now_iso()
        cursor = await conn.execute(
            "UPDATE articles SET status='REMOVED', removed_at=?, updated_at=? "
            "WHERE id=? AND source_type='CUSTOM_DOC' AND status='ACTIVE'", (now, now, article_id)
        )
        if not cursor.rowcount:
            await conn.rollback()
            return False
        await self._vector_store.purge_article_chunks(conn, article_id)
        await conn.commit()
        return True

    async def ingest_custom_document(
        self,
        conn: aiosqlite.Connection,
        payload: CustomDocumentRequest,
    ) -> ArticleSummary:
        """Store and index a custom Markdown/text knowledge base document."""
        slug = re.sub(r"[^a-z0-9]+", "-", payload.title.lower()).strip("-") or "doc"
        doc_url = payload.url.strip() if payload.url else f"custom://{slug}-{hashlib.sha256(payload.title.encode()).hexdigest()[:8]}"
        article_id = deterministic_article_id(doc_url)
        now = utc_now_iso()
        content_hash = hashlib.sha256(
            f"{payload.title}\n{payload.category}\n{payload.folder}\n{payload.content}".encode("utf-8")
        ).hexdigest()

        cur = await conn.execute("SELECT source_type FROM articles WHERE id = ?", (article_id,))
        existing = await cur.fetchone()
        if existing and existing[0] != "CUSTOM_DOC":
            raise ValueError("A custom document cannot replace a sitemap article")
        if existing is None:
            await conn.execute(
                """
                INSERT INTO articles (
                    id, url, source_type, title, category, folder, raw_html,
                    clean_markdown, content_hash, sitemap_lastmod, status, created_at, updated_at, removed_at
                ) VALUES (?, ?, 'CUSTOM_DOC', ?, ?, ?, '', ?, ?, NULL, 'ACTIVE', ?, ?, NULL)
                """,
                (
                    article_id,
                    doc_url,
                    payload.title.strip(),
                    payload.category.strip(),
                    payload.folder.strip(),
                    payload.content.strip(),
                    content_hash,
                    now,
                    now,
                ),
            )
        else:
            await conn.execute(
                """
                UPDATE articles
                SET title = ?, category = ?, folder = ?, clean_markdown = ?,
                    content_hash = ?, status = 'ACTIVE', updated_at = ?, removed_at = NULL
                WHERE id = ?
                """,
                (
                    payload.title.strip(),
                    payload.category.strip(),
                    payload.folder.strip(),
                    payload.content.strip(),
                    content_hash,
                    now,
                    article_id,
                ),
            )

        parsed = ParsedArticle(
            url=doc_url,
            title=payload.title.strip(),
            category=payload.category.strip(),
            folder=payload.folder.strip(),
            raw_html="",
            clean_markdown=payload.content.strip(),
            content_hash=content_hash,
            image_urls=[],
            image_items=[],
        )
        chunks = chunk_markdown(article_id, parsed)
        await self._vector_store.replace_article_chunks(conn, article_id, chunks)
        await conn.commit()

        return ArticleSummary(
            id=article_id,
            url=doc_url,
            source_type="CUSTOM_DOC",
            title=parsed.title,
            category=parsed.category,
            folder=parsed.folder,
            status="ACTIVE",
            updated_at=now,
        )

    async def _load_image_captions_for_articles(
        self,
        conn: aiosqlite.Connection,
        article_ids: list[str],
    ) -> dict[str, list[str]]:
        if not article_ids:
            return {}
        placeholders = ",".join("?" for _ in article_ids)
        cur = await conn.execute(
            f"""
            SELECT article_id, image_url, caption_json
            FROM article_images
            WHERE article_id IN ({placeholders}) AND status = 'ACTIVE' AND caption_json != '{{}}'
            """,
            article_ids,
        )
        mapping: dict[str, list[str]] = {}
        for row in await cur.fetchall():
            aid = str(row["article_id"]) + ":" + str(row["image_url"])
            try:
                cap = json.loads(str(row["caption_json"]))
                summary = str(cap.get("summary", "")).strip()
                if summary:
                    mapping.setdefault(aid, []).append(summary)
            except json.JSONDecodeError:
                continue
        return mapping

    async def ask(
        self,
        conn: aiosqlite.Connection,
        payload: AskRequest,
    ) -> AskResponseData:
        """Retrieve active context, synthesize grounded answer, or escalate honestly."""
        config = await self.get_brain_config(conn)
        threshold = float(config.get("escalation_threshold", "0.15"))

        hits = await self._vector_store.search(
            conn,
            query=payload.question,
            top_k=max(2, payload.top_k),
            category=payload.category,
        )
        hits = [hit for hit in hits if _supports(payload.question, hit)]

        # Optional query expansion when initial hits look sparse
        overlap = _lexical_overlap(payload.question, hits)
        if not self._settings.offline_mock_mode and (not hits or overlap < threshold):
            rewrite_prompt = load_prompt("query_rewrite", "v1")
            rw_res = await self._router.complete_structured(
                conn,
                operation="query_rewrite",
                system_prompt=rewrite_prompt.body,
                user_content=payload.question,
                response_schema=QueryRewriteOutput,
                prompt_id=rewrite_prompt.prompt_id,
                prompt_version=rewrite_prompt.version,
                tier=rewrite_prompt.model_tier,
                max_tokens=200,
            )
            seen_ids = {h.chunk_id for h in hits}
            for alt_q in rw_res.parsed.queries[:2]:
                for extra_hit in await self._vector_store.search(
                    conn, query=alt_q, top_k=payload.top_k, category=payload.category
                ):
                    if extra_hit.chunk_id not in seen_ids and _supports(payload.question, extra_hit):
                        hits.append(extra_hit)
                        seen_ids.add(extra_hit.chunk_id)
            hits.sort(key=lambda h: h.score, reverse=True)
            hits = hits[: max(2, payload.top_k)]
            overlap = _lexical_overlap(payload.question, hits)

        if not hits or overlap < threshold:
            task_id: str | None = None
            if payload.auto_escalate:
                task_id = await self._escalations.create_task(
                    conn,
                    question=payload.question,
                    caller_service=payload.caller_service,
                    context={"reason": "insufficient_kb_evidence", "overlap": round(overlap, 3)},
                )
            await conn.commit()
            return AskResponseData(
                question=payload.question,
                answered=False,
                confidence="UNKNOWN",
                answer=(
                    "I do not have verified information in the knowledge base to answer this "
                    "question reliably."
                    + (f" I have created expert escalation task {task_id}." if task_id else "")
                ),
                citations=[],
                escalation_task_id=task_id,
                missing_info_note="No active passage sufficiently supported the requested topic and capability.",
                model_used=self._router.resolve_model("balanced", payload.model_override),
                prompt_version="rag_answer:v1",
            )

        rag_prompt = load_prompt("rag_answer", "v1")
        system_prompt = rag_prompt.body.format(
            company_name=config.get("company_name", "Support Team"),
            product_name=config.get("product_name", "Software Product"),
            soul_instructions=config.get("soul_instructions", "Answer strictly from context."),
        )

        ranked = hits
        hits = hits[:payload.top_k]
        context_lines = []
        for h in hits:
            context_lines.append(
                f"<chunk id='{h.chunk_id}' kind='{h.source_kind}' title='{h.title}' "
                f"category='{h.category} > {h.folder}' url='{h.url or 'internal'}'>\n"
                f"{h.content}\n</chunk>"
            )
        user_msg = (
            f"<question>\n{payload.question}\n</question>\n\n"
            f"<context_chunks>\n" + "\n".join(context_lines) + "\n</context_chunks>"
        )

        excerpts: dict[str, tuple[int, str]] = {}
        if self._settings.offline_mock_mode:
            for hit in hits:
                markdown = hit.content
                if hit.article_id and hit.source_kind == "ARTICLE_TEXT":
                    cur = await conn.execute(
                        "SELECT clean_markdown FROM articles WHERE id=? AND status='ACTIVE'",
                        (hit.article_id,),
                    )
                    article = await cur.fetchone()
                    if article:
                        markdown = article["clean_markdown"]
                excerpt = _source_excerpt(payload.question, markdown, hit.content)
                if excerpt[1]:
                    excerpts[hit.chunk_id] = excerpt

        def _offline_rag() -> RagSynthesisOutput:
            lead = hits[0]
            same_article = [hit for hit in hits if hit.chunk_id in excerpts and
                            (hit.chunk_id == lead.chunk_id or
                             (lead.article_id and hit.article_id == lead.article_id))]
            top = max(same_article, key=lambda hit: excerpts[hit.chunk_id][0], default=None)
            if top is None or excerpts[top.chunk_id][0] < 2:
                # A closely ranked source can provide actual steps where the
                # lead source only describes the capability.
                top = next((hit for hit in hits if hit.chunk_id in excerpts
                            and excerpts[hit.chunk_id][0] == 2), top)
            if top is None:
                return RagSynthesisOutput(
                    answered=False, confidence="UNKNOWN", cited_chunk_ids=[],
                    answer="I found related material, but could not select a complete evidence excerpt.",
                    missing_info_note="The retrieved text did not contain a complete relevant passage.",
                )
            return RagSynthesisOutput(
                answered=True,
                confidence="HIGH" if _strong_evidence(payload.question, [top], ranked) else "MEDIUM",
                answer=f"Offline mock · Evidence excerpt from '{top.title}'\n\n{excerpts[top.chunk_id][1]}",
                cited_chunk_ids=[top.chunk_id],
                missing_info_note="This excerpt may omit prerequisites or steps. Check the full source before acting.",
            )

        call_res = await self._router.complete_structured(
            conn,
            operation="rag_answer",
            system_prompt=system_prompt,
            user_content=user_msg,
            response_schema=RagSynthesisOutput,
            prompt_id=rag_prompt.prompt_id,
            prompt_version=rag_prompt.version,
            tier=rag_prompt.model_tier,
            model_override=payload.model_override,
            offline_builder=_offline_rag,
            max_tokens=1400,
        )
        synth: RagSynthesisOutput = call_res.parsed

        cited_hits = [h for h in hits if h.chunk_id in synth.cited_chunk_ids and _supports(payload.question, h)]
        if set(synth.cited_chunk_ids) - {h.chunk_id for h in cited_hits}:
            cited_hits = []
        if not cited_hits and synth.answered:
            synth.answer = "I could not verify the answer against the retrieved sources."
        if not synth.answered or synth.confidence == "UNKNOWN" or not cited_hits:
            task_id = None
            if payload.auto_escalate:
                task_id = await self._escalations.create_task(
                    conn,
                    question=payload.question,
                    caller_service=payload.caller_service,
                    context={"reason": "llm_marked_unknown", "note": synth.missing_info_note},
                )
            await conn.commit()
            return AskResponseData(
                question=payload.question,
                answered=False,
                confidence="UNKNOWN",
                answer=synth.answer,
                citations=[],
                escalation_task_id=task_id,
                missing_info_note=synth.missing_info_note or "Insufficient context in retrieved chunks.",
                model_used=call_res.model,
                prompt_version=f"{call_res.prompt_id}:{call_res.prompt_version}",
            )

        if synth.confidence == "HIGH" and not _strong_evidence(payload.question, cited_hits, ranked):
            synth.confidence = "MEDIUM"

        article_ids = [h.article_id for h in cited_hits if h.article_id]
        cap_map = await self._load_image_captions_for_articles(conn, article_ids)

        citations = [
            CitationItem(
                chunk_id=h.chunk_id,
                source_kind=h.source_kind,
                article_id=h.article_id,
                title=h.title,
                url=h.url,
                category=h.category,
                folder=h.folder,
                snippet=h.content,
                image_urls=h.image_urls,
                image_captions=[cap for url in h.image_urls for cap in cap_map.get(f"{h.article_id}:{url}", [])],
            )
            for h in cited_hits
        ]
        await conn.commit()
        return AskResponseData(
            question=payload.question,
            answered=True,
            confidence=synth.confidence,
            answer=synth.answer,
            citations=citations,
            escalation_task_id=None,
            missing_info_note=synth.missing_info_note,
            model_used=call_res.model,
            prompt_version=f"{call_res.prompt_id}:{call_res.prompt_version}",
        )
