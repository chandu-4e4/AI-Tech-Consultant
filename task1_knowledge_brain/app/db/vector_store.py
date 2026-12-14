"""SQLite float32 NumPy vector + FTS5 hybrid storage and retrieval."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal, Protocol, Sequence
import aiosqlite
import numpy as np
from numpy.typing import NDArray

from app.models.schemas import SearchHit


EMBEDDING_DIM = 384


class EmbeddingProvider(Protocol):
    """Protocol for text embedding providers."""

    def embed_texts(self, texts: Sequence[str]) -> list[NDArray[np.float32]]:
        """Return L2-normalized float32 embeddings for each input text."""
        ...


class DeterministicHashEmbedder:
    """Zero-network deterministic hashed token-trigram embedder for offline tests/fallback."""

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self._dim = dim

    def embed_texts(self, texts: Sequence[str]) -> list[NDArray[np.float32]]:
        vectors: list[NDArray[np.float32]] = []
        for text in texts:
            vec = np.zeros(self._dim, dtype=np.float32)
            tokens = re.findall(r"[a-z0-9]+", text.lower())
            features: list[str] = []
            for tok in tokens:
                features.append(tok)
                if len(tok) >= 3:
                    for i in range(len(tok) - 2):
                        features.append(tok[i : i + 3])
            for feat in features:
                digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self._dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = float(np.linalg.norm(vec))
            if norm > 0.0:
                vec /= norm
            vectors.append(vec)
        return vectors


class FastEmbedProvider:
    """Local ONNX embedding provider using fastembed with lazy model initialization."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        self._model_name = model_name
        self._model: object | None = None

    def _ensure_model(self) -> object:
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self._model_name)
        return self._model

    def embed_texts(self, texts: Sequence[str]) -> list[NDArray[np.float32]]:
        if not texts:
            return []
        model = self._ensure_model()
        raw_vecs = list(model.embed(list(texts)))  # type: ignore[attr-defined]
        out: list[NDArray[np.float32]] = []
        for raw in raw_vecs:
            arr = np.asarray(raw, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            if norm > 0.0:
                arr = arr / norm
            out.append(arr)
        return out


def build_embedder(provider: str, offline_mock_mode: bool) -> EmbeddingProvider:
    """Create the configured embedder, falling back to deterministic hash in offline mode."""
    if offline_mock_mode or provider == "hash":
        return DeterministicHashEmbedder()
    return FastEmbedProvider()


@dataclass(frozen=True)
class ChunkInput:
    """Chunk payload ready to be embedded and indexed."""

    chunk_id: str
    source_kind: str
    article_id: str | None
    expert_knowledge_id: str | None
    chunk_index: int
    title: str
    url: str | None
    category: str
    folder: str
    content: str
    image_urls: list[str]


def serialize_vector(vec: NDArray[np.float32]) -> bytes:
    """Convert a float32 NumPy vector to raw bytes for SQLite BLOB storage."""
    return vec.astype(np.float32, copy=False).tobytes()


def deserialize_vector(blob: bytes) -> NDArray[np.float32]:
    """Convert SQLite BLOB bytes back to a float32 NumPy vector."""
    return np.frombuffer(blob, dtype=np.float32)


def _fts_query(raw_query: str) -> str:
    tokens = sorted(evidence_terms(raw_query))
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:12])


@dataclass(frozen=True)
class _CandidateRow:
    chunk_id: str
    source_kind: Literal["ARTICLE_TEXT", "IMAGE_CAPTION", "EXPERT_KNOWLEDGE"]
    article_id: str | None
    title: str
    url: str | None
    category: str
    folder: str
    content: str
    image_urls: list[str]
    cosine: float


def evidence_terms(text: str) -> set[str]:
    text = re.sub(r"\bset\s+up\b", " ", text, flags=re.I)
    stop = set("do did a an the how what which why can could for from this that with and are does where "
               "when was you your have into inside shown appears use using screenshot settings "
               "would should about configure enable change set get add edit".split())
    terms = {w.removesuffix("s") if len(w) > 4 else w
             for w in re.findall(r"\w{2,}", text.lower()) if w not in stop}
    return terms or set(re.findall(r"\w{3,}", text.lower()))


# Normalize common product-documentation paraphrases without expanding generic
# words such as "account" into a capability.
_MAILBOX = re.compile(r"\b(?:e[- ]?mail|mail)\s+accounts?\b|\bmailbox(?:es)?\b", re.I)
_ACTION_GROUPS = (
    r"create|creat(?:e|es|ed|ing|ion)|add(?:s|ed|ing)?|set\s*up|provision",
    r"connect(?:s|ed|ing|ion)?|integrat(?:e|es|ed|ing|ion)|link(?:s|ed|ing)?",
    r"import(?:s|ed|ing)?|upload(?:s|ed|ing)?",
    r"export(?:s|ed|ing)?|download(?:s|ed|ing)?",
    r"configure|configuring|enable|activate|set\s*up",
)
_ACTION = re.compile(r"\b(?:" + "|".join(_ACTION_GROUPS) + r")\b", re.I)
_GLUE = set(("i my me please show tell new existing own need want setup steps step procedure instructions "
             "information brilliant directories directorie website site support help connect create "
             "integrate link import upload export download account platform live enabled enable "
             "open go find manage explain guide native built directly name them these those").split())


@lru_cache(maxsize=20000)
def topic_terms(text: str) -> frozenset[str]:
    text = re.sub(r"\bCSS styles?\b", "CSS", _MAILBOX.sub("mailbox", text), flags=re.I)
    return frozenset(evidence_terms(text) - _GLUE)


@lru_cache(maxsize=256)
def requested_object(query: str) -> frozenset[str]:
    """Isolate the object of a procedural request before destination/context."""
    action = _ACTION.search(query)
    if not action or "screenshot" in query.lower():
        return frozenset()
    phrase = re.split(r"\b(?:to|on|in|for|via|using|as|from|with)\b|[?.!,]",
                      query[action.end():], maxsplit=1, flags=re.I)[0]
    phrase = re.sub(r"\b(?:globally|nightly|daily|weekly|monthly)\b", "", phrase, flags=re.I)
    return topic_terms(phrase) - {"automated", "renewal"}


def supports_request(query: str, title: str, body: str) -> bool:
    terms = topic_terms(query)
    body_terms = topic_terms(body)
    support = terms & (body_terms | topic_terms(title))
    required = requested_object(query)
    # Require body evidence as well as coverage of the object. A title can
    # supply an object qualifier when the body names the same capability.
    return bool(terms & body_terms and required <= support and
                support and len(support) / len(terms) >= 0.4)


def action_support(query: str, text: str) -> bool:
    """Find an action applied to the requested object in a local text span."""
    request = _ACTION.search(query)
    target = requested_object(query)
    if not request or not target:
        return False
    for group in _ACTION_GROUPS:
        if not re.fullmatch(group, request[0], re.I):
            continue
        for action in re.finditer(r"\b(?:" + group + r")\b", text, re.I):
            if action.start() and re.search(
                r"\b(?:when|after|before|already|used|by)\s*$",
                text[max(0, action.start()-24):action.start()], re.I,
            ):
                continue
            span = re.split(r"[.!?;\n]|\b(?:to|for|before|after)\b",
                            text[action.end():action.end()+100], maxsplit=1, flags=re.I)[0]
            if target <= topic_terms(" ".join(span.split()[:9])):
                return True
    return False


_SETUP = re.compile(r"\b(?:set\s*up|configure|enable|activate|configuration)\b", re.I)


def setup_support(body: str, terms: set[str]) -> float:
    """Reward instructions acting on the topic, ignoring incidental purpose clauses."""
    best = 0
    for action in _SETUP.finditer(body):
        # Bound the object to a short local phrase, never across sentences.
        phrase = re.split(r"[.!?;\n]|\b(?:for|before|after|to)\b",
                          body[action.end():action.end() + 120], maxsplit=1, flags=re.I)[0]
        target = " ".join(phrase.split()[:8])
        best = max(best, len(terms & evidence_terms(target)))
    return best / len(terms) if best >= 2 else 0.0


class HybridVectorStore:
    """Manages atomic chunk indexing, deletion, and Reciprocal Rank Fusion search."""

    def __init__(self, embedder: EmbeddingProvider, *, live: bool = False) -> None:
        self._live = live
        self._embedder = embedder

    async def _insert_chunks(
        self,
        conn: aiosqlite.Connection,
        chunks: Sequence[ChunkInput],
    ) -> int:
        if not chunks:
            return 0
        vectors = self._embedder.embed_texts([c.content for c in chunks])
        for chunk, vec in zip(chunks, vectors, strict=True):
            metadata = json.dumps(
                {
                    "title": chunk.title,
                    "url": chunk.url,
                    "category": chunk.category,
                    "folder": chunk.folder,
                    "image_urls": chunk.image_urls,
                },
                ensure_ascii=False,
            )
            await conn.execute(
                """
                INSERT INTO article_chunks (
                    id, source_kind, article_id, expert_knowledge_id,
                    chunk_index, content, embedding_blob, metadata_json, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')
                """,
                (
                    chunk.chunk_id,
                    chunk.source_kind,
                    chunk.article_id,
                    chunk.expert_knowledge_id,
                    chunk.chunk_index,
                    chunk.content,
                    serialize_vector(vec),
                    metadata,
                ),
            )
            await conn.execute(
                """
                INSERT INTO chunks_fts (chunk_id, title, category, folder, content)
                VALUES (?, ?, ?, ?, ?)
                """,
                (chunk.chunk_id, chunk.title, chunk.category, chunk.folder, chunk.content),
            )
        return len(chunks)

    async def replace_article_chunks(
        self,
        conn: aiosqlite.Connection,
        article_id: str,
        chunks: Sequence[ChunkInput],
    ) -> int:
        """Atomically purge prior chunks for an article and insert new embedded chunks."""
        await self.purge_article_chunks(conn, article_id)
        return await self._insert_chunks(conn, chunks)

    async def upsert_expert_chunk(
        self,
        conn: aiosqlite.Connection,
        chunk: ChunkInput,
    ) -> None:
        """Insert or replace an active expert-knowledge chunk."""
        assert chunk.expert_knowledge_id is not None
        await self.purge_expert_chunk(conn, chunk.expert_knowledge_id)
        await self._insert_chunks(conn, [chunk])

    async def purge_expert_chunk(
        self, conn: aiosqlite.Connection, expert_knowledge_id: str
    ) -> None:
        """Remove vector and FTS5 rows belonging to an expert knowledge entry."""
        cursor = await conn.execute(
            "SELECT id FROM article_chunks WHERE expert_knowledge_id = ?",
            (expert_knowledge_id,),
        )
        rows = await cursor.fetchall()
        for row in rows:
            await conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (row["id"],))
        await conn.execute(
            "DELETE FROM article_chunks WHERE expert_knowledge_id = ?",
            (expert_knowledge_id,),
        )

    async def purge_article_chunks(self, conn: aiosqlite.Connection, article_id: str) -> None:
        """Remove all vector and FTS5 rows belonging to an article."""
        cursor = await conn.execute(
            "SELECT id FROM article_chunks WHERE article_id = ?", (article_id,)
        )
        rows = await cursor.fetchall()
        for row in rows:
            await conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (row["id"],))
        await conn.execute("DELETE FROM article_chunks WHERE article_id = ?", (article_id,))

    async def search(
        self,
        conn: aiosqlite.Connection,
        query: str,
        top_k: int = 5,
        category: str | None = None,
    ) -> list[SearchHit]:
        """Run hybrid cosine + FTS5 search with Reciprocal Rank Fusion over ACTIVE chunks."""
        query_vecs = self._embedder.embed_texts([query])
        if not query_vecs:
            return []
        q_vec = query_vecs[0]

        sql = """
            SELECT a.source_type, a.url, c.id, c.source_kind, c.article_id, c.content, c.embedding_blob, c.metadata_json
            FROM article_chunks c
            LEFT JOIN articles a ON c.article_id = a.id
            WHERE c.status = 'ACTIVE'
              AND (c.article_id IS NULL OR a.status = 'ACTIVE')
        """
        # Unversioned legacy captions may have come from a mock run.
        if self._live:
            sql += """
              AND (c.source_kind != 'IMAGE_CAPTION' OR EXISTS (
                  SELECT 1 FROM article_images i WHERE i.article_id=c.article_id
                  AND i.status='ACTIVE' AND i.prompt_version LIKE 'live:%'
                  AND i.image_url=json_extract(c.metadata_json, '$.image_urls[0]')
              ))
            """
        params: list[str] = []
        cursor = await conn.execute(sql, params)
        rows = await cursor.fetchall()
        if not rows:
            return []

        candidates: dict[str, _CandidateRow] = {}
        vector_scored: list[tuple[str, float]] = []

        for row in rows:
            # Older samples may still contain portal navigation and promotional chunks.
            if row["source_type"] == "SITEMAP" and re.search(
                r"/support/(?:home|solutions(?:/(?:folders/)?\d+)?)/?$", str(row["url"])
            ):
                continue
            meta = json.loads(row["metadata_json"])
            row_category = str(meta.get("category", "Uncategorized"))
            if category and row_category.lower() != category.lower():
                continue

            chunk_id = str(row["id"])
            vec = deserialize_vector(bytes(row["embedding_blob"]))
            sim = float(np.dot(q_vec, vec)) if vec.shape == q_vec.shape else 0.0
            vector_scored.append((chunk_id, sim))
            raw_kind = str(row["source_kind"])
            source_kind: Literal["ARTICLE_TEXT", "IMAGE_CAPTION", "EXPERT_KNOWLEDGE"] = (
                "IMAGE_CAPTION"
                if raw_kind == "IMAGE_CAPTION"
                else ("EXPERT_KNOWLEDGE" if raw_kind == "EXPERT_KNOWLEDGE" else "ARTICLE_TEXT")
            )
            raw_imgs = meta.get("image_urls")
            img_list = [str(u) for u in raw_imgs] if isinstance(raw_imgs, list) else []
            raw_url = meta.get("url")
            raw_aid = row["article_id"]
            candidates[chunk_id] = _CandidateRow(
                chunk_id=chunk_id,
                source_kind=source_kind,
                article_id=str(raw_aid) if raw_aid is not None else None,
                title=str(meta.get("title", "")),
                url=str(raw_url) if raw_url is not None else None,
                category=row_category,
                folder=str(meta.get("folder", "General")),
                content=str(row["content"]),
                image_urls=img_list,
                cosine=sim,
            )

        if not candidates:
            return []

        vector_scored.sort(key=lambda item: item[1], reverse=True)
        vec_ranks = {cid: rank + 1 for rank, (cid, _) in enumerate(vector_scored[: top_k * 4])}

        fts_ranks: dict[str, int] = {}
        fts_expr = _fts_query(query)
        if fts_expr:
            fts_cursor = await conn.execute(
                """
                SELECT chunk_id, bm25(chunks_fts) AS rank_score
                FROM chunks_fts
                WHERE chunks_fts MATCH ?
                ORDER BY rank_score
                LIMIT ?
                """,
                (fts_expr, top_k * 4),
            )
            fts_rows = await fts_cursor.fetchall()
            rank_idx = 1
            for frow in fts_rows:
                cid = str(frow["chunk_id"])
                if cid in candidates:
                    fts_ranks[cid] = rank_idx
                    rank_idx += 1

        terms = topic_terms(query)
        if not terms:
            return []
        setup_query = bool(_SETUP.search(query))
        setup_terms = evidence_terms(query) if setup_query else set()
        target = requested_object(query)
        rrf_k = 60.0
        fused: list[tuple[str, float]] = []
        for cid, info in candidates.items():
            rrf = 0.0
            if cid in vec_ranks:
                rrf += 1.0 / (rrf_k + vec_ranks[cid])
            if cid in fts_ranks:
                rrf += 1.0 / (rrf_k + fts_ranks[cid])
            # Blend cosine similarity slightly so ordering breaks ties cleanly
            blended = rrf + max(0.0, info.cosine) * 0.01
            body = info.content
            if info.source_kind == "IMAGE_CAPTION" and body.startswith("[Screenshot in "):
                body = body.partition("\n")[2]
            matched = terms & topic_terms(body)
            title_match = terms & topic_terms(info.title)
            support = matched if info.source_kind == "IMAGE_CAPTION" else matched | title_match
            coverage = len(support) / len(terms)
            title = "" if info.source_kind == "IMAGE_CAPTION" else info.title
            if coverage < 0.4 or not support:
                continue
            blended += coverage * 0.10 + len(matched) / len(terms) * 0.04
            if info.source_kind != "IMAGE_CAPTION":
                blended += len(title_match) / len(terms) * 0.025
            elif "screenshot" in query.lower():
                blended += 0.04
            if setup_query:
                # Direct action-object matches carry the same weight as topic coverage.
                blended += 0.10 * setup_support(body, setup_terms)
            if target and target <= support:
                headings = "\n".join(line.lstrip("# ") for line in body.splitlines() if line.startswith("#"))
                if action_support(query, title) or action_support(query, headings):
                    blended += 0.16
                elif not setup_query and action_support(query, body):
                    blended += 0.03
            fused.append((cid, blended))

        fused.sort(key=lambda item: item[1], reverse=True)

        hits: list[SearchHit] = []
        for cid, score in fused[:top_k]:
            if score < fused[0][1] * 0.70:
                break
            info = candidates[cid]
            hits.append(
                SearchHit(
                    chunk_id=cid,
                    source_kind=info.source_kind,
                    article_id=info.article_id,
                    title=info.title,
                    url=info.url,
                    category=info.category,
                    folder=info.folder,
                    content=info.content,
                    score=round(score, 6),
                    image_urls=list(info.image_urls) if info.source_kind == "IMAGE_CAPTION" else [],
                )
            )
        return hits
