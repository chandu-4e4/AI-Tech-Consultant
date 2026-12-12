"""Lightweight MCP JSON-RPC 2.0 handler exposing Knowledge Brain tools."""

from __future__ import annotations

from typing import Any
import aiosqlite

from app.db.vector_store import HybridVectorStore
from app.models.schemas import AskRequest
from app.services.escalation import EscalationService
from app.services.rag import RagService


MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_knowledge_base",
        "description": "Hybrid vector + keyword search over active help center articles, screenshots, and expert answers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "default": 5},
                "category": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "ask_knowledge_brain",
        "description": "Ask a grounded product question; returns cited answer or creates an expert escalation when unknown.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "caller_service": {"type": "string", "default": "API"},
                "top_k": {"type": "integer", "default": 6},
            },
            "required": ["question"],
        },
    },
    {
        "name": "create_escalation",
        "description": "Create an OPEN task for a human expert when the knowledge base lacks an answer.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "caller_service": {"type": "string", "default": "API"},
                "note": {"type": "string", "default": ""},
            },
            "required": ["question"],
        },
    },
]


async def handle_mcp_jsonrpc(
    body: dict[str, Any],
    *,
    conn: aiosqlite.Connection,
    vector_store: HybridVectorStore,
    rag_service: RagService,
    escalation_service: EscalationService,
) -> dict[str, Any]:
    """Dispatch an MCP JSON-RPC 2.0 request to Task 1 services."""
    req_id = body.get("id")
    method = str(body.get("method", ""))
    params = body.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "knowledge-brain-mcp", "version": "0.1.0"},
                "capabilities": {"tools": {}},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

    if method == "tools/call":
        name = str(params.get("name", ""))
        args = params.get("arguments") or {}

        if name == "search_knowledge_base":
            hits = await vector_store.search(
                conn,
                query=str(args.get("query", "")),
                top_k=int(args.get("top_k", 5)),
                category=args.get("category"),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json_dumps([h.model_dump() for h in hits])}]
                },
            }

        if name == "ask_knowledge_brain":
            caller = str(args.get("caller_service", "API"))
            valid_caller = caller if caller in {"UI", "TASK2_INBOX", "TASK3_SOW", "API"} else "API"
            ans = await rag_service.ask(
                conn,
                AskRequest(
                    question=str(args.get("question", "")),
                    caller_service=valid_caller,  # type: ignore[arg-type]
                    top_k=int(args.get("top_k", 6)),
                ),
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": ans.model_dump_json()}]},
            }

        if name == "create_escalation":
            caller = str(args.get("caller_service", "API"))
            valid_caller = caller if caller in {"UI", "TASK2_INBOX", "TASK3_SOW", "API"} else "API"
            tid = await escalation_service.create_task(
                conn,
                question=str(args.get("question", "")),
                caller_service=valid_caller,
                context={"note": str(args.get("note", ""))},
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json_dumps({"task_id": tid})}]},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unknown tool: {name}"},
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def json_dumps(obj: object) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)
