"""FastAPI entrypoint for Task 1: The Knowledge Brain."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator, Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.db.database import init_db
from app.db.vector_store import HybridVectorStore, build_embedder
from app.models.schemas import ApiResponse, ErrorDetail
from app.routes.admin_api import router as admin_api_router
from app.routes.articles import router as articles_router
from app.routes.ask import router as ask_router
from app.routes.crawl import router as crawl_router
from app.routes.escalations import router as escalations_router
from app.routes.health import router as health_router
from app.routes.mcp import router as mcp_router
from app.routes.ui import router as ui_router
from app.services.escalation import EscalationService
from app.services.llm_router import ClaudeRouter, LlmCredentialError
from app.services.rag import RagService
from app.services.sync_scheduler import DailySyncScheduler
from app.services.vision import VisionService


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = custom_settings or get_settings()
    embedder = build_embedder(settings.embedding_provider, settings.offline_mock_mode)
    vector_store = HybridVectorStore(embedder, live=not settings.offline_mock_mode)
    router = ClaudeRouter(settings)
    vision_service = VisionService(settings, router)
    escalation_service = EscalationService(vector_store)
    rag_service = RagService(settings, vector_store, router, escalation_service)
    scheduler = DailySyncScheduler(settings, vector_store, vision_service=vision_service)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        await init_db(settings.db_path)
        await scheduler.start()
        try:
            yield
        finally:
            await scheduler.shutdown()

    app_instance = FastAPI(
        title="AI Tech Consultant — Task 1: The Knowledge Brain",
        version="0.2.0",
        description="Polite, multimodal, daily-synced product knowledge memory and API.",
        lifespan=lifespan,
    )
    if settings.offline_mock_mode:
        from starlette.middleware.base import RequestResponseEndpoint
        from starlette.responses import Response

        @app_instance.middleware("http")
        async def label_mock(request: Request, call_next: RequestResponseEndpoint) -> Response:
            response = await call_next(request)
            response.headers["X-Model-Mode"] = "OFFLINE MOCK MODE"
            return response

    app_instance.state.settings = settings
    app_instance.state.vector_store = vector_store
    app_instance.state.llm_router = router
    app_instance.state.vision_service = vision_service
    app_instance.state.escalation_service = escalation_service
    app_instance.state.rag_service = rag_service
    app_instance.state.scheduler = scheduler

    @app_instance.exception_handler(LlmCredentialError)
    async def llm_cred_handler(_: Request, exc: LlmCredentialError) -> JSONResponse:
        body = ApiResponse[None](
            success=False,
            message="LLM credentials are missing or unconfigured.",
            data=None,
            error=ErrorDetail(code="LLM_ERROR", details=str(exc)),
        )
        return JSONResponse(status_code=503, content=body.model_dump())

    @app_instance.exception_handler(HTTPException)
    async def http_exc_handler(_: Request, exc: HTTPException) -> JSONResponse:
        code: Literal["NOT_FOUND", "INVALID_INPUT"] = (
            "NOT_FOUND" if exc.status_code == 404 else "INVALID_INPUT"
        )
        body = ApiResponse[None](
            success=False,
            message="Request failed.",
            data=None,
            error=ErrorDetail(code=code, details=str(exc.detail)),
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app_instance.exception_handler(RequestValidationError)
    async def validation_exc_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        body = ApiResponse[None](
            success=False,
            message="Validation failed.",
            data=None,
            error=ErrorDetail(code="INVALID_INPUT", details=str(exc.errors())),
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    app_instance.include_router(health_router)
    app_instance.include_router(crawl_router)
    app_instance.include_router(articles_router)
    app_instance.include_router(ask_router)
    app_instance.include_router(escalations_router)
    app_instance.include_router(admin_api_router)
    app_instance.include_router(mcp_router)
    app_instance.include_router(ui_router)
    return app_instance


app = create_app()
