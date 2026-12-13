"""Brain Soul config and LLM cost/latency telemetry endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.db.database import open_db, utc_now_iso
from app.models.schemas import (
    ApiResponse,
    BrainConfigUpdate,
    MetricsSummary,
    ModelMetricRow,
)


router = APIRouter(prefix="/api/v1", tags=["admin-metrics"])


@router.get("/config", response_model=ApiResponse[dict[str, str]])
async def get_brain_config(request: Request) -> ApiResponse[dict[str, str]]:
    """Return current Brain Soul configuration."""
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        cur = await conn.execute("SELECT key, value FROM brain_config")
        data = {str(r["key"]): str(r["value"]) for r in await cur.fetchall()}
        return ApiResponse[dict[str, str]](
            success=True,
            message="Brain configuration retrieved.",
            data=data,
        )
    finally:
        await conn.close()


@router.post("/config", response_model=ApiResponse[dict[str, str]])
async def update_brain_config(
    payload: BrainConfigUpdate,
    request: Request,
) -> ApiResponse[dict[str, str]]:
    """Update business soul instructions, company name, or escalation threshold."""
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        now = utc_now_iso()
        updates = {
            "company_name": payload.company_name.strip(),
            "product_name": payload.product_name.strip(),
            "soul_instructions": payload.soul_instructions.strip(),
            "escalation_threshold": payload.escalation_threshold.strip(),
        }
        for key, value in updates.items():
            await conn.execute(
                """
                INSERT INTO brain_config (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )
        await conn.commit()
        return ApiResponse[dict[str, str]](
            success=True,
            message="Brain configuration updated.",
            data=updates,
        )
    finally:
        await conn.close()


@router.get("/metrics", response_model=ApiResponse[MetricsSummary])
async def get_metrics(request: Request) -> ApiResponse[MetricsSummary]:
    """Return aggregated cost, token, and latency telemetry across models and prompts."""
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        cur = await conn.execute(
            """
            SELECT execution_mode, operation, CASE WHEN execution_mode='UNVERIFIED' THEN 'UNVERIFIED HISTORY' ELSE model END AS model, prompt_version,
                   COUNT(*) AS calls,
                   SUM(success) AS success_count,
                   SUM(input_tokens) AS total_input_tokens,
                   SUM(output_tokens) AS total_output_tokens,
                   SUM(CASE WHEN execution_mode='LIVE' THEN cost_usd ELSE 0 END) AS total_cost_usd,
                   SUM(CASE WHEN execution_mode='LIVE' THEN cost_inr ELSE 0 END) AS total_cost_inr,
                   AVG(latency_ms) AS avg_latency_ms
            FROM llm_telemetry
            GROUP BY execution_mode, operation, model, prompt_version
            ORDER BY calls DESC
            """
        )
        rows = await cur.fetchall()
        breakdown = [
            ModelMetricRow(
                operation=str(r["operation"]),
                execution_mode=str(r["execution_mode"]),
                model=str(r["model"]),
                prompt_version=str(r["prompt_version"]),
                calls=int(r["calls"]),
                success_count=int(r["success_count"] or 0),
                total_input_tokens=int(r["total_input_tokens"] or 0),
                total_output_tokens=int(r["total_output_tokens"] or 0),
                total_cost_usd=round(float(r["total_cost_usd"] or 0.0), 6),
                total_cost_inr=round(float(r["total_cost_inr"] or 0.0), 4),
                avg_latency_ms=round(float(r["avg_latency_ms"] or 0.0), 2),
            )
            for r in rows
        ]
        summary = MetricsSummary(
            total_calls=sum(b.calls for b in breakdown),
            total_cost_usd=round(sum(b.total_cost_usd for b in breakdown), 6),
            total_cost_inr=round(sum(b.total_cost_inr for b in breakdown), 4),
            breakdown=breakdown,
        )
        return ApiResponse[MetricsSummary](
            success=True,
            message="Telemetry summary retrieved.",
            data=summary,
        )
    finally:
        await conn.close()
