"""Phase 2 tests: Vision captioning, RAG citations, escalations + undo, MCP, UI, and eval harness."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import open_db
from app.db.vector_store import HybridVectorStore
from app.main import create_app
from app.models.schemas import AskRequest, CustomDocumentRequest
from app.services.crawler import CrawlerService
from app.services.escalation import EscalationService
from app.services.llm_router import ClaudeRouter
from app.services.rag import RagService
from app.services.vision import VisionService
from evals.run_evals import evaluate_model


# Valid 1x1 PNG bytes for image download tests
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


async def test_multimodal_vision_captioning_and_deduplication(
    test_settings: Settings,
    vector_store: HybridVectorStore,
) -> None:
    router = ClaudeRouter(test_settings)
    vision = VisionService(test_settings, router)
    crawler = CrawlerService(test_settings, vector_store, vision_service=vision)

    sitemap_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://support.example.com/s/p1</loc><lastmod>2026-10-01</lastmod></url>
      <url><loc>https://support.example.com/s/p2</loc><lastmod>2026-10-01</lastmod></url>
    </urlset>"""

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if u.endswith("/sitemap.xml"):
            return httpx.Response(200, text=sitemap_xml)
        if u.endswith("/p1"):
            return httpx.Response(
                200,
                text="<html><body><article><h1>Stripe Setup</h1><p>Click save.</p>"
                "<img src='/img/stripe-toggle.png' alt='Stripe Live Mode Toggle' width='400' height='200'/>"
                "</article></body></html>",
            )
        if u.endswith("/p2"):
            # Duplicate image bytes at different URL -> must reuse caption without extra Vision LLM call
            return httpx.Response(
                200,
                text="<html><body><article><h1>Stripe Mirror</h1><p>Also click save.</p>"
                "<img src='/img/stripe-toggle-copy.png' alt='Stripe Live Mode Toggle' width='400' height='200'/>"
                "</article></body></html>",
            )
        if u.endswith(".png"):
            return httpx.Response(200, content=TINY_PNG, headers={"content-type": "image/png"})
        return httpx.Response(404)

    conn = await open_db(test_settings.db_path)
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            job = await crawler.run_full_crawl(conn, http_client=client)
            assert job.status == "COMPLETED"
            assert job.added_count == 2

        # Only 1 vision_caption telemetry call because the 2nd image matched image_hash
        tel_cur = await conn.execute(
            "SELECT COUNT(*) FROM llm_telemetry WHERE operation = 'vision_caption'"
        )
        tel_row = await tel_cur.fetchone()
        assert tel_row is not None and int(tel_row[0]) == 1

        # Screenshot-only detail ("Stripe Live Mode Toggle") must be retrievable via IMAGE_CAPTION chunk
        hits = await vector_store.search(conn, "Stripe Live Mode Toggle", top_k=3)
        assert any(h.source_kind == "IMAGE_CAPTION" for h in hits)
    finally:
        await conn.close()


async def test_rag_custom_doc_escalation_learn_and_undo_cycle(
    test_settings: Settings,
    vector_store: HybridVectorStore,
) -> None:
    router = ClaudeRouter(test_settings)
    escalations = EscalationService(vector_store)
    rag = RagService(test_settings, vector_store, router, escalations)

    conn = await open_db(test_settings.db_path)
    try:
        # 1. Unknown question -> honest UNKNOWN + OPEN escalation task
        unknown_ans = await rag.ask(
            conn,
            AskRequest(
                question="What is the secret quantum billing passcode xyz987?",
                caller_service="TASK2_INBOX",
            ),
        )
        assert unknown_ans.answered is False
        assert unknown_ans.confidence == "UNKNOWN"
        assert unknown_ans.escalation_task_id is not None
        task_id = unknown_ans.escalation_task_id

        # 2. Human expert resolves -> immediately retrievable on next ask
        resolved = await escalations.resolve_task(
            conn,
            task_id=task_id,
            expert_answer="Quantum billing passcode xyz987 is managed in Billing > Enterprise Keys.",
            answered_by="Senior Lead",
        )
        assert resolved.status == "RESOLVED"
        assert resolved.knowledge_active is True

        learned_ans = await rag.ask(
            conn,
            AskRequest(question="What is the secret quantum billing passcode xyz987?", caller_service="UI"),
        )
        assert learned_ans.answered is True
        assert any(c.source_kind == "EXPERT_KNOWLEDGE" for c in learned_ans.citations)

        # 3. Undo learned knowledge -> removed from retrieval immediately
        undone = await escalations.undo_task_knowledge(conn, task_id=task_id)
        assert undone.status == "OPEN"
        assert undone.knowledge_active is False

        after_undo = await rag.ask(
            conn,
            AskRequest(
                question="What is the secret quantum billing passcode xyz987?",
                caller_service="API",
                auto_escalate=False,
            ),
        )
        assert after_undo.answered is False

        # 4. Custom document ingestion
        doc = await rag.ingest_custom_document(
            conn,
            CustomDocumentRequest(
                title="Refund Policy SOP",
                category="Policies",
                folder="Billing",
                content="Full refunds are approved within 14 calendar days of purchase.",
            ),
        )
        assert doc.source_type == "CUSTOM_DOC"
        sop_ans = await rag.ask(conn, AskRequest(question="What is the 14 calendar days refund policy?"))
        assert sop_ans.answered is True
        assert any(c.title == "Refund Policy SOP" for c in sop_ans.citations)
    finally:
        await conn.close()


def test_missing_api_key_fails_honestly_without_fabricating(tmp_path: Path) -> None:
    live_no_key = Settings(
        db_path=tmp_path / "live_no_key.db",
        images_dir=tmp_path / "images",
        anthropic_api_key="",
        offline_mock_mode=False,
        daily_sync_enabled=False,
        embedding_provider="hash",
    )
    app = create_app(live_no_key)
    with TestClient(app) as client:
        client.post(
            "/api/v1/documents",
            json={
                "title": "Billing Guide",
                "category": "Billing",
                "folder": "General",
                "content": "Billing settings live under Finance > Billing.",
            },
        )
        resp = client.post("/api/v1/ask", json={"question": "Where do billing settings live?"})
        assert resp.status_code == 503
        body = resp.json()
        assert body["success"] is False
        assert body["error"]["code"] == "LLM_ERROR"


def test_ui_screens_mcp_and_metrics_endpoints(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/escalations").status_code == 200
        assert client.get("/admin").status_code == 200

        # Add custom doc via API then ask via UI form and MCP
        doc_resp = client.post(
            "/api/v1/documents",
            json={
                "title": "Stripe Webhook Setup",
                "category": "Payments",
                "folder": "Stripe",
                "content": "Configure Stripe webhooks in Finance > Payment Settings.",
            },
        )
        assert doc_resp.status_code == 200

        ui_ask = client.post("/ask", data={"question": "How do I configure Stripe webhooks?"})
        assert ui_ask.status_code == 200
        assert "Stripe Webhook Setup" in ui_ask.text

        # MCP initialize, tools/list, tools/call
        mcp_list = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert mcp_list.status_code == 200
        tool_names = [t["name"] for t in mcp_list.json()["result"]["tools"]]
        assert "ask_knowledge_brain" in tool_names

        mcp_call = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "ask_knowledge_brain", "arguments": {"question": "Stripe webhooks"}},
            },
        )
        assert mcp_call.status_code == 200
        payload = json.loads(mcp_call.json()["result"]["content"][0]["text"])
        assert payload["answered"] is True

        metrics = client.get("/api/v1/metrics")
        assert metrics.status_code == 200
        assert metrics.json()["data"]["total_calls"] >= 1


async def test_eval_suite_has_20_cases_and_runs_offline_harness(test_settings: Settings) -> None:
    dataset_path = Path(__file__).resolve().parent.parent / "evals" / "dataset.json"
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert len(cases) >= 20

    report = await evaluate_model(
        test_settings.claude_fast_model,
        cases,
        test_settings,
        seed_offline_fixture=True,
    )
    assert report["total_cases"] == 20
    assert report["accuracy_pct"] >= 90.0
