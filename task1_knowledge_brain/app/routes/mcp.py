"""MCP JSON-RPC endpoint exposing Knowledge Brain tools."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Request

from app.db.database import open_db
from app.services.mcp_server import handle_mcp_jsonrpc


router = APIRouter(tags=["mcp"])


@router.post("/mcp")
async def mcp_endpoint(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """Handle MCP JSON-RPC 2.0 calls (initialize, tools/list, tools/call)."""
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        return await handle_mcp_jsonrpc(
            payload,
            conn=conn,
            vector_store=request.app.state.vector_store,
            rag_service=request.app.state.rag_service,
            escalation_service=request.app.state.escalation_service,
        )
    finally:
        await conn.close()
