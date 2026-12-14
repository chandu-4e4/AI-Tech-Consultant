"""Regression cases for short requests, near misses and complete source excerpts."""

import pytest

from app.config import Settings
from app.db.database import open_db
from app.db.vector_store import HybridVectorStore
from app.models.schemas import AskRequest, CustomDocumentRequest
from app.services.escalation import EscalationService
from app.services.llm_router import ClaudeRouter
from app.services.rag import RagService, _source_excerpt


@pytest.mark.parametrize(
    "question,title,expected",
    [
        ("How do I create an email account?", "Create and manage mailboxes", "Save the mailbox."),
        ("Where can I set up a new mailbox?", "Create and manage mailboxes", "Save the mailbox."),
        ("How do I import members via CSV?", "Import members from CSV", "Select Import Members."),
        ("How do I connect a domain?", "Connect a custom domain", "Enter your domain name."),
        ("How do I connect a quantum processor to Brilliant Directories?", None, ""),
        ("How do I integrate a biometric iris scanner?", None, ""),
        ("Can I connect a quantum chip?", None, ""),
        ("How do I create a directory administrator mailbox for a satellite modem?", None, ""),
    ],
)
async def test_cited_procedure_or_escalation(
    test_settings: Settings, vector_store: HybridVectorStore,
    question: str, title: str | None, expected: str,
) -> None:
    db = await open_db(test_settings.db_path)
    try:
        rag = RagService(test_settings, vector_store, ClaudeRouter(test_settings), EscalationService(vector_store))
        for name, content in (
            ("Add members manually", "Create a member account. Enter the email address as the username."),
            ("Connect a mailbox to Outlook", "In Outlook, link the existing mailbox to an Outlook profile."),
            ("Create and manage mailboxes", "## Add a mailbox\n\n- Open the Mailboxes tab.\n\n- Save the mailbox."),
            ("Import members from CSV", "# Import members\n\n- Select Import Members.\n\n- Upload the CSV file."),
            ("Connect a custom domain", "Connect a domain to Brilliant Directories. Enter your domain name."),
        ):
            await rag.ingest_custom_document(db, CustomDocumentRequest(title=name, content=content))
        result = await rag.ask(db, AskRequest(question=question, auto_escalate=True))
        assert result.model_used == "OFFLINE MOCK MODE"
        if title:
            assert result.answered
            assert result.citations[0].title == title
            assert expected in result.answer
            assert result.missing_info_note
            assert result.escalation_task_id is None
        else:
            assert not result.answered and result.confidence == "UNKNOWN"
            assert result.citations == [] and result.escalation_task_id
            no_escalation = await rag.ask(db, AskRequest(question=question, auto_escalate=False))
            assert not no_escalation.answered and no_escalation.escalation_task_id is None
    finally:
        await db.close()


def test_excerpt_discards_partial_paragraphs_in_oversized_sections() -> None:
    opening = "Before creating a mailbox, " + "review all settings. " * 100
    step = "- Click Add a mailbox and save."
    end = "- Review all mailbox settings and confirm all changes."
    _, excerpt = _source_excerpt(
        "How do I create an email account?",
        f"## Add a mailbox\n\n{opening}\n\n{step}\n\n{end}",
        f"{opening[-73:]}\n\n{step}\n\n{end[:30]}",
    )
    assert excerpt == step
