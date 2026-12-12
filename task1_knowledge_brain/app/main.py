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
from app.routes.articles import router as articles_router
from app.routes.crawl import router as crawl_router
from app.routes.health import router as health_router
from app.services.sync_scheduler import DailySyncScheduler


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = custom_settings or get_settings()
    embedder = build_embedder(settings.embedding_provider, settings.offline_mock_mode)
    vector_store = HybridVectorStore(embedder)
    scheduler = DailySyncScheduler(settings, vector_store)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        await init_db(settings.db_path)
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown()

    app_instance = FastAPI(
        title="AI Tech Consultant — Task 1: The Knowledge Brain",
        version="0.1.0",
        description="Polite, multimodal, daily-synced product knowledge memory and API.",
        lifespan=lifespan,
    )
    app_instance.state.settings = settings
    app_instance.state.vector_store = vector_store
    app_instance.state.scheduler = scheduler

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
    return app_instance


app = create_app()
