"""Evaluation runner comparing Task 1 Claude models across >=20 test cases."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import tempfile
from pathlib import Path
from typing import Any

TASK_ROOT = Path(__file__).resolve().parent.parent
if str(TASK_ROOT) not in sys.path:
    sys.path.insert(0, str(TASK_ROOT))

from app.config import Settings, get_settings
from app.db.database import init_db, open_db
from app.db.vector_store import HybridVectorStore, build_embedder
from app.models.schemas import AskRequest, CustomDocumentRequest, CitationItem
from app.services.escalation import EscalationService
from app.services.llm_router import ClaudeRouter
from app.services.rag import RagService


def _seed_eval_fixture_kb(rag_service: RagService, conn: Any) -> Any:
    """Seed minimal fixture KB ONLY when running in --offline-mock harness validation."""
    docs = [
        ("Connect Stripe Gateway", "Finance", "Payment Settings", "Go to Finance > Payment Settings and enter Stripe API keys for recurring billing renewals."),
        ("Change Header Logo", "Design", "Brand Images", "Open Design Settings > Brand Images to upload your header logo. Add Custom CSS in Design Settings."),
        ("Create Membership Plans", "Finance", "Membership Plans", "Navigate to Finance > Membership Plans to configure pricing and recurring billing."),
        ("Custom Domain CNAME", "Settings", "Domain Manager", "Open Domain Manager and add a CNAME DNS record pointing to your site host."),
        ("Export Members CSV", "Members", "Search Members", "Use Search Members > Actions > Export to download member records as CSV."),
        ("Enable Google reCAPTCHA", "Settings", "General Settings", "In General Settings > Security, enable Google reCAPTCHA on signup forms."),
        ("Edit Email Templates", "Emails", "Email Templates", "Open Emails > Email Templates to customize automated welcome emails."),
        ("Moderate Member Reviews", "Interactions", "Member Reviews", "Visit Interactions > Member Reviews to approve or reject pending reviews."),
        ("Payment Settings Screenshot", "Finance", "Screenshots", "[Screenshot] Payment Settings screenshot shows Test Mode toggle enabled and webhook URL path /api/stripe/webhook."),
        ("Menu and Design Screenshots", "Design", "Screenshots", "[Screenshot] Menu Manager screenshot shows Save Menu button; Header Design tab highlighted; Grid View dropdown selected in Search Results layout."),
    ]
    async def _run() -> None:
        for title, cat, fld, content in docs:
            doc = await rag_service.ingest_custom_document(
                conn,
                CustomDocumentRequest(title=title, category=cat, folder=fld, content=content),
            )
            if fld == "Screenshots":
                # Synthetic captions exercise evidence selection, never vision accuracy.
                await conn.execute(
                    "UPDATE article_chunks SET source_kind='IMAGE_CAPTION', "
                    "metadata_json=json_set(metadata_json,'$.image_urls',json_array(?)) WHERE article_id=?",
                    (f"https://fixture.invalid/{doc.id}.png", doc.id),
                )
        for name in ("Legacy Flash Uploader X99", "Classic Widget V1"):
            removed = await rag_service.ingest_custom_document(
                conn, CustomDocumentRequest(title=name, category="Archive", folder="Removed",
                                            content=f"Instructions for {name} before retirement.")
            )
            await rag_service.deactivate_document(conn, removed.id)
        await conn.commit()
    return _run()


def citation_counts(citations: list[CitationItem], keywords: list[str], image: bool) -> tuple[int, int]:
    """Count precise sources and distinct expected evidence terms covered."""
    covered: set[str] = set()
    relevant = 0
    for citation in citations:
        if image and (citation.source_kind != "IMAGE_CAPTION" or not citation.image_urls):
            continue
        evidence = " ".join([citation.snippet, *citation.image_captions]).lower()
        matches = {k for k in keywords if k in evidence}
        if matches and len(matches) * 2 >= len(keywords):
            relevant += 1
            covered.update(matches)
    return relevant, len(covered)


async def evaluate_model(
    model_name: str,
    cases: list[dict[str, Any]],
    settings: Settings,
    seed_offline_fixture: bool = False,
) -> dict[str, Any]:
    """Run all eval cases for one model and compute quality, cost, and latency metrics."""
    if not settings.offline_mock_mode and not settings.anthropic_api_key.strip():
        raise RuntimeError(
            "ANTHROPIC_API_KEY is required for live evals. Pass --offline-mock only for harness testing."
        )

    embedder = build_embedder(settings.embedding_provider, settings.offline_mock_mode)
    vector_store = HybridVectorStore(embedder, live=not settings.offline_mock_mode)
    router = ClaudeRouter(settings)
    escalations = EscalationService(vector_store)
    rag_service = RagService(settings, vector_store, router, escalations)

    if seed_offline_fixture and not settings.offline_mock_mode:
        raise ValueError("Offline fixtures require mock mode")
    await init_db(settings.db_path)
    conn = await open_db(settings.db_path)
    try:
        if seed_offline_fixture:
            await _seed_eval_fixture_kb(rag_service, conn)

        expected_docs = cited_docs = correct_docs = 0
        passed = answers = correct_sources = sources = covered = expected = 0
        latencies: list[float] = []
        case_results: list[dict[str, Any]] = []

        for case in cases:
            t0 = time.perf_counter()
            ans = await rag_service.ask(
                conn,
                AskRequest(
                    question=str(case["question"]),
                    caller_service="API",
                    model_override=model_name,
                    auto_escalate=True,
                ),
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(dt_ms)

            expect_ans = bool(case["expect_answered"])
            keywords = [str(k).lower() for k in case.get("expected_keywords", [])]
            keywords = [k for k in keywords if k != "screenshot"]
            precise, recalled = citation_counts(ans.citations, keywords, case["kind"] == "screenshot")
            sources += len(ans.citations)
            correct_sources += precise
            expected += len(keywords)
            covered += recalled
            # Synthetic gold titles are only valid in the isolated fixture corpus.
            target = case.get("fixture_source") if seed_offline_fixture else None
            source_ok = None
            if target:
                expected_docs += 1
                cited = {c.title for c in ans.citations}
                cited_docs += len(cited)
                correct_docs += int(target in cited)
                source_ok = cited == {target}
            escalated = False
            if ans.escalation_task_id:
                cur = await conn.execute(
                    "SELECT 1 FROM expert_tasks WHERE id=? AND status='OPEN' AND question=?",
                    (ans.escalation_task_id, case["question"]),
                )
                escalated = await cur.fetchone() is not None
            if expect_ans:
                hits = sum(k in ans.answer.lower() for k in keywords)
                answer_ok = ans.answered and hits >= max(1, (len(keywords) + 1) // 2)
                ok = source_ok is not False and answer_ok and precise == len(ans.citations) and precise > 0 and not escalated
            else:
                answer_ok = not ans.answered and ans.confidence == "UNKNOWN"
                ok = answer_ok and not ans.citations and escalated
            answers += int(answer_ok)

            if ok:
                passed += 1
            case_results.append(
                {
                    "id": case["id"],
                    "kind": case["kind"],
                    "passed": ok,
                    "answer_match": answer_ok,
                    "fixture_source_match": source_ok,
                    "open_escalation": escalated,
                    "relevant_citations": precise,
                    "citation_count": len(ans.citations),
                    "evidence_terms_found": recalled,
                    "answered": ans.answered,
                    "confidence": ans.confidence,
                    "latency_ms": round(dt_ms, 1),
                }
            )

        # This router belongs to one run, including auxiliary rewrites and retries.
        total_usd = router.run_cost_usd
        total_inr = total_usd * settings.usd_to_inr
        lat_sorted = sorted(latencies)
        p95 = lat_sorted[int(0.95 * (len(lat_sorted) - 1))] if lat_sorted else 0.0

        return {
            "model": router.resolve_model("balanced", model_name),
            "answer_keyword_accuracy_pct": round(100 * answers / len(cases), 2) if cases else None,
            "fixture_source_precision_pct": round(100 * correct_docs / cited_docs, 2) if cited_docs else None,
            "fixture_source_recall_pct": round(100 * correct_docs / expected_docs, 2) if expected_docs else None,
            "citation_precision_pct": round(100 * correct_sources / sources, 2) if sources else None,
            "citation_evidence_recall_pct": round(100 * covered / expected, 2) if expected else None,
            "cost_basis": "no API calls" if settings.offline_mock_mode else "estimated from API usage",
            "offline_mock": settings.offline_mock_mode,
            "total_cases": len(cases),
            "passed": passed,
            "accuracy_pct": round((passed / len(cases)) * 100.0, 2) if cases else 0.0,
            "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
            "p95_latency_ms": round(p95, 2),
            "total_cost_usd": round(total_usd, 6),
            "total_cost_inr": round(total_inr, 4),
            "cost_per_question_inr": round(total_inr / len(cases), 4) if cases else 0.0,
            "cases": case_results,
        }
    finally:
        await conn.close()


async def main_async(offline_mock: bool) -> dict[str, Any]:
    base = get_settings()
    if base.offline_mock_mode and not offline_mock:
        raise ValueError("Use --offline-mock for simulated evaluation")

    dataset_path = Path(__file__).resolve().parent / "dataset.json"
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))

    models = ["OFFLINE MOCK MODE"] if offline_mock else [base.claude_fast_model, base.claude_balanced_model]
    reports = []
    for m in models:
        with tempfile.TemporaryDirectory() as tmp:
            settings = base.model_copy(update={"db_path": Path(tmp) / "eval.db",
                                               "offline_mock_mode": offline_mock, "daily_sync_enabled": False})
            if not offline_mock:
                if not base.db_path.exists():
                    raise ValueError("Missing knowledge database")
                source = await open_db(base.db_path)
                dest = await open_db(settings.db_path)
                try:
                    await source.backup(dest)
                finally:
                    await source.close()
                    await dest.close()
            reports.append(await evaluate_model(m, cases, settings, seed_offline_fixture=offline_mock))
    return {"dataset_size": len(cases), "models": reports}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Task 1 >=20-case evaluation suite.")
    parser.add_argument(
        "--offline-mock",
        action="store_true",
        help="Validate eval harness with deterministic offline mocks (does NOT count as live evals).",
    )
    args = parser.parse_args()
    summary = asyncio.run(main_async(offline_mock=args.offline_mock))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
