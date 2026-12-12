"""Evaluation runner comparing Task 1 Claude models across >=20 test cases."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

TASK_ROOT = Path(__file__).resolve().parent.parent
if str(TASK_ROOT) not in sys.path:
    sys.path.insert(0, str(TASK_ROOT))

from app.config import Settings, get_settings
from app.db.database import init_db, open_db
from app.db.vector_store import HybridVectorStore, build_embedder
from app.models.schemas import AskRequest, CustomDocumentRequest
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
            await rag_service.ingest_custom_document(
                conn,
                CustomDocumentRequest(title=title, category=cat, folder=fld, content=content),
            )
    return _run()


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
    vector_store = HybridVectorStore(embedder)
    router = ClaudeRouter(settings)
    escalations = EscalationService(vector_store)
    rag_service = RagService(settings, vector_store, router, escalations)

    await init_db(settings.db_path)
    conn = await open_db(settings.db_path)
    try:
        if seed_offline_fixture:
            await _seed_eval_fixture_kb(rag_service, conn)

        passed = 0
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
                    auto_escalate=False,
                ),
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(dt_ms)

            expect_ans = bool(case["expect_answered"])
            keywords = [str(k).lower() for k in case.get("expected_keywords", [])]
            haystack = (
                ans.answer + " " + " ".join(c.title + " " + c.snippet for c in ans.citations)
            ).lower()

            if expect_ans:
                kw_hits = sum(1 for kw in keywords if kw in haystack)
                ok = ans.answered and (not keywords or kw_hits >= max(1, len(keywords) // 2))
            else:
                ok = not ans.answered and ans.confidence == "UNKNOWN"

            if ok:
                passed += 1
            case_results.append(
                {
                    "id": case["id"],
                    "kind": case["kind"],
                    "passed": ok,
                    "answered": ans.answered,
                    "confidence": ans.confidence,
                    "latency_ms": round(dt_ms, 1),
                }
            )

        met_cur = await conn.execute(
            """
            SELECT COALESCE(SUM(cost_usd), 0) AS usd, COALESCE(SUM(cost_inr), 0) AS inr
            FROM llm_telemetry
            WHERE model = ?
            """,
            (model_name,),
        )
        met_row = await met_cur.fetchone()
        total_usd = float(met_row["usd"]) if met_row else 0.0
        total_inr = float(met_row["inr"]) if met_row else 0.0
        lat_sorted = sorted(latencies)
        p95 = lat_sorted[int(0.95 * (len(lat_sorted) - 1))] if lat_sorted else 0.0

        return {
            "model": model_name,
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
    if offline_mock:
        eval_db = TASK_ROOT / "data" / "eval_mock.db"
        if eval_db.exists():
            eval_db.unlink()
        settings = Settings(
            db_path=eval_db,
            offline_mock_mode=True,
            daily_sync_enabled=False,
        )
    else:
        settings = base

    dataset_path = Path(__file__).resolve().parent / "dataset.json"
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))

    models = [settings.claude_fast_model, settings.claude_balanced_model]
    reports = []
    for m in models:
        reports.append(
            await evaluate_model(m, cases, settings, seed_offline_fixture=offline_mock)
        )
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
