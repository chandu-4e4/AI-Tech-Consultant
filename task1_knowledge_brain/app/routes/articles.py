"""Article inspection and hybrid search endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.db.database import open_db
from app.models.schemas import (
    ApiResponse,
    ArticleDetail,
    ArticleImageDetail,
    ArticleSummary,
    SearchRequest,
    SearchResponseData,
)


router = APIRouter(prefix="/api/v1", tags=["knowledge"])


@router.get("/articles", response_model=ApiResponse[list[ArticleSummary]])
async def list_articles(
    request: Request,
    status: str = Query(default="ACTIVE", pattern="^(ACTIVE|REMOVED|ALL)$"),
    category: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
) -> ApiResponse[list[ArticleSummary]]:
    """List indexed knowledge articles filtered by status and optional category."""
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        clauses: list[str] = []
        params: list[str | int] = []
        if status != "ALL":
            clauses.append("status = ?")
            params.append(status)
        if category:
            clauses.append("LOWER(category) = LOWER(?)")
            params.append(category)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)

        cur = await conn.execute(
            f"""
            SELECT id, url, source_type, title, category, folder, status, updated_at
            FROM articles
            {where_sql}
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            params,
        )
        rows = await cur.fetchall()
        items = [
            ArticleSummary(
                id=str(r["id"]),
                url=str(r["url"]),
                source_type=r["source_type"],
                title=str(r["title"]),
                category=str(r["category"]),
                folder=str(r["folder"]),
                status=r["status"],
                updated_at=str(r["updated_at"]),
            )
            for r in rows
        ]
        return ApiResponse[list[ArticleSummary]](
            success=True,
            message=f"Retrieved {len(items)} article(s).",
            data=items,
        )
    finally:
        await conn.close()


@router.get("/articles/{article_id}", response_model=ApiResponse[ArticleDetail])
async def get_article(article_id: str, request: Request) -> ApiResponse[ArticleDetail]:
    """Return full article markdown and associated image metadata."""
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        cur = await conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,))
        row = await cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Article {article_id} not found")

        img_cur = await conn.execute(
            "SELECT id, image_url, local_path, alt_text, caption_json, status FROM article_images WHERE article_id = ?",
            (article_id,),
        )
        img_rows = await img_cur.fetchall()
        images = [
            ArticleImageDetail(
                id=str(ir["id"]),
                image_url=str(ir["image_url"]),
                local_path=str(ir["local_path"]),
                alt_text=str(ir["alt_text"]),
                caption_json=str(ir["caption_json"]),
                status=ir["status"],
            )
            for ir in img_rows
        ]
        detail = ArticleDetail(
            id=str(row["id"]),
            url=str(row["url"]),
            source_type=row["source_type"],
            title=str(row["title"]),
            category=str(row["category"]),
            folder=str(row["folder"]),
            status=row["status"],
            updated_at=str(row["updated_at"]),
            clean_markdown=str(row["clean_markdown"]),
            content_hash=str(row["content_hash"]),
            sitemap_lastmod=row["sitemap_lastmod"],
            images=images,
        )
        return ApiResponse[ArticleDetail](
            success=True,
            message="Article retrieved.",
            data=detail,
        )
    finally:
        await conn.close()


@router.post("/search", response_model=ApiResponse[SearchResponseData])
async def search_knowledge_base(
    payload: SearchRequest,
    request: Request,
) -> ApiResponse[SearchResponseData]:
    """Run hybrid vector + FTS5 search over ACTIVE knowledge chunks."""
    settings = request.app.state.settings
    vector_store = request.app.state.vector_store
    conn = await open_db(settings.db_path)
    try:
        hits = await vector_store.search(
            conn,
            query=payload.query,
            top_k=payload.top_k,
            category=payload.category,
        )
        return ApiResponse[SearchResponseData](
            success=True,
            message=f"Found {len(hits)} matching chunk(s).",
            data=SearchResponseData(query=payload.query, hits=hits),
        )
    finally:
        await conn.close()
