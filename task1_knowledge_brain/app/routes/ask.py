"""Grounded Q&A and custom knowledge document ingestion endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.db.database import open_db
from app.models.schemas import (
    ApiResponse,
    ArticleSummary,
    AskRequest,
    AskResponseData,
    CustomDocumentRequest,
)


router = APIRouter(prefix="/api/v1", tags=["rag"])


@router.post("/ask", response_model=ApiResponse[AskResponseData])
async def ask_knowledge_brain(
    payload: AskRequest,
    request: Request,
) -> ApiResponse[AskResponseData]:
    """Answer a question strictly from active KB articles, screenshots, and expert memory."""
    settings = request.app.state.settings
    rag_service = request.app.state.rag_service
    conn = await open_db(settings.db_path)
    try:
        answer = await rag_service.ask(conn, payload)
        return ApiResponse[AskResponseData](
            success=True,
            message="Answer synthesized." if answer.answered else "Escalated due to insufficient KB evidence.",
            data=answer,
        )
    finally:
        await conn.close()


@router.post("/documents", response_model=ApiResponse[ArticleSummary])
async def ingest_custom_document(
    payload: CustomDocumentRequest,
    request: Request,
) -> ApiResponse[ArticleSummary]:
    """Ingest a custom Markdown/text document into the Knowledge Brain."""
    settings = request.app.state.settings
    rag_service = request.app.state.rag_service
    conn = await open_db(settings.db_path)
    try:
        summary = await rag_service.ingest_custom_document(conn, payload)
        return ApiResponse[ArticleSummary](
            success=True,
            message="Custom document indexed.",
            data=summary,
        )
    finally:
        await conn.close()
