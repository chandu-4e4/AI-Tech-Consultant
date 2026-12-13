"""Overlapping sources and confidence calibration in the offline knowledge brain."""

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.db.database import open_db
from app.db.vector_store import HybridVectorStore
from app.models.schemas import AskRequest, CustomDocumentRequest
from app.services.escalation import EscalationService
from app.services.llm_router import ClaudeRouter
from app.services.rag import RagService
from evals.run_evals import _seed_eval_fixture_kb


async def test_setup_evidence_and_citation(
    test_settings: Settings, vector_store: HybridVectorStore
) -> None:
    cases = json.loads((Path(__file__).parents[1] / "evals/dataset.json").read_text("utf-8"))
    case = next(item for item in cases if item["id"] == "T1-TXT-10")
    db = await open_db(test_settings.db_path)
    try:
        rag = RagService(test_settings, vector_store, ClaudeRouter(test_settings), EscalationService(vector_store))
        await _seed_eval_fixture_kb(rag, db)
        hits = await vector_store.search(db, case["question"])
        assert [h.title for h in hits] == [case["fixture_source"], "Connect Stripe Gateway"]
        answer = await rag.ask(db, AskRequest(question=case["question"]))
        assert answer.confidence == "MEDIUM"
        assert [c.title for c in answer.citations] == [case["fixture_source"]]
    finally:
        await db.close()


@pytest.mark.parametrize("reverse", [True, False])
async def test_instructions_outrank_incidental_mentions(
    test_settings: Settings, vector_store: HybridVectorStore, reverse: bool
) -> None:
    db = await open_db(test_settings.db_path)
    try:
        rag = RagService(test_settings, vector_store, ClaudeRouter(test_settings), EscalationService(vector_store))
        docs = [
            ("Service credentials", "Enter an access key for nightly database backups."),
            ("Schedule manager", "Open Tasks and configure database backups."),
        ]
        for title, content in reversed(docs) if reverse else docs:
            await rag.ingest_custom_document(db, CustomDocumentRequest(title=title, content=content))
        result = await rag.ask(db, AskRequest(question="How do I set up nightly database backups?"))
        assert result.citations[0].title == "Schedule manager"
        assert result.confidence == "MEDIUM"
        credentials = await rag.ask(db, AskRequest(question="Where do I enter an access key?"))
        assert credentials.citations[0].title == "Service credentials"
        assert credentials.confidence == "HIGH"
    finally:
        await db.close()


async def test_close_competitor_limits_confidence_even_with_one_requested_hit(
    test_settings: Settings, vector_store: HybridVectorStore
) -> None:
    db = await open_db(test_settings.db_path)
    try:
        rag = RagService(test_settings, vector_store, ClaudeRouter(test_settings), EscalationService(vector_store))
        for title in ("Desktop", "Mobile"):
            await rag.ingest_custom_document(db, CustomDocumentRequest(
                title=title, content=f"Open {title} to configure security alerts."
            ))
        result = await rag.ask(db, AskRequest(question="Configure security alerts", top_k=1))
        assert len(result.citations) == 1
        assert result.confidence == "MEDIUM"
    finally:
        await db.close()
