"""Anthropic Claude router with model tiering, schema-repair retries, and SQLite telemetry."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, TypeVar, cast
import aiosqlite
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.db.database import utc_now_iso


TModel = TypeVar("TModel", bound=BaseModel)


# USD per 1M tokens (input, output)
MODEL_PRICING_USD_PER_M: dict[str, tuple[float, float]] = {
    "claude-haiku-4-5": (0.80, 4.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-3-7-sonnet-latest": (3.00, 15.00),
    "claude-opus-4-1": (15.00, 75.00),
    "claude-opus-4-6": (15.00, 75.00),
}


class LlmCredentialError(RuntimeError):
    """Raised when live Claude inference is requested without ANTHROPIC_API_KEY."""


@dataclass(frozen=True)
class StructuredCallResult:
    """Wrapper holding validated model output and telemetry metadata."""

    parsed: Any
    model: str
    prompt_id: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_inr: float
    latency_ms: int


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Compute estimated USD cost from token counts using pricing table."""
    in_rate, out_rate = MODEL_PRICING_USD_PER_M.get(model, (3.00, 15.00))
    return (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate


def _strip_json_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


class ClaudeRouter:
    """Centralized Claude client handling model routing, retries, schema repair, and telemetry."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.run_cost_usd = 0.0

    def resolve_model(self, tier: str, model_override: str | None = None) -> str:
        """Resolve tier ('fast' | 'balanced') or explicit model name."""
        if self._settings.offline_mock_mode:
            return "OFFLINE MOCK MODE"
        if model_override:
            return model_override
        if tier == "fast":
            return self._settings.claude_fast_model
        return self._settings.claude_balanced_model

    async def _log_telemetry(
        self,
        conn: aiosqlite.Connection,
        operation: str,
        model: str,
        prompt_id: str,
        prompt_version: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        latency_ms: int,
        success: bool,
    ) -> None:
        self.run_cost_usd += cost_usd
        await conn.execute(
            """
            INSERT INTO llm_telemetry (
                id, operation, model, prompt_id, prompt_version,
                input_tokens, output_tokens, cost_usd, cost_inr,
                latency_ms, success, created_at, execution_mode
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                operation,
                model,
                prompt_id,
                prompt_version,
                input_tokens,
                output_tokens,
                round(cost_usd, 8),
                round(cost_usd * self._settings.usd_to_inr, 6),
                latency_ms,
                1 if success else 0,
                utc_now_iso(),
                "OFFLINE MOCK MODE" if self._settings.offline_mock_mode else "LIVE",
            ),
        )

    async def complete_structured(
        self,
        conn: aiosqlite.Connection,
        *,
        operation: str,
        system_prompt: str,
        user_content: str | list[dict[str, Any]],
        response_schema: type[TModel],
        prompt_id: str,
        prompt_version: str,
        tier: str = "balanced",
        model_override: str | None = None,
        offline_builder: Callable[[], TModel] | None = None,
        max_tokens: int = 1200,
    ) -> StructuredCallResult:
        """Execute Claude call with strict Pydantic JSON validation, retries, and telemetry."""
        model = self.resolve_model(tier, model_override)
        start = time.perf_counter()

        if self._settings.offline_mock_mode:
            if offline_builder is None:
                raise RuntimeError(f"No offline_builder provided for operation={operation}")
            parsed = offline_builder()
            latency_ms = int((time.perf_counter() - start) * 1000)
            in_tok = out_tok = 0
            cost_usd = 0.0
            await self._log_telemetry(
                conn,
                operation,
                model,
                prompt_id,
                prompt_version,
                in_tok,
                out_tok,
                cost_usd,
                latency_ms,
                True,
            )
            return StructuredCallResult(
                parsed=parsed,
                model=model,
                prompt_id=prompt_id,
                prompt_version=prompt_version,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=cost_usd,
                cost_inr=cost_usd * self._settings.usd_to_inr,
                latency_ms=latency_ms,
            )

        if not self._settings.anthropic_api_key.strip():
            raise LlmCredentialError(
                "ANTHROPIC_API_KEY is required when OFFLINE_MOCK_MODE=false."
            )

        import anthropic

        client = anthropic.AsyncAnthropic(api_key=self._settings.anthropic_api_key)
        schema_json = json.dumps(response_schema.model_json_schema(), indent=2)
        augmented_system = (
            f"{system_prompt}\n\n"
            f"Respond ONLY with raw JSON matching this JSON Schema:\n{schema_json}"
        )

        messages: list[dict[str, Any]] = [{"role": "user", "content": user_content}]
        total_in = 0
        total_out = 0
        last_err: Exception | None = None

        try:
            for repair_attempt in range(3):
                raw_text = ""
                for net_attempt in range(3):
                    try:
                        resp = await client.messages.create(
                            model=model,
                            max_tokens=max_tokens,
                            system=augmented_system,
                            messages=cast(Any, messages),
                        )
                        total_in += int(getattr(resp.usage, "input_tokens", 0))
                        total_out += int(getattr(resp.usage, "output_tokens", 0))
                        text_blocks = [
                            str(getattr(b, "text", ""))
                            for b in resp.content
                            if getattr(b, "type", "") == "text"
                        ]
                        raw_text = "\n".join(text_blocks)
                        break
                    except Exception as exc:
                        last_err = exc
                        status_code = getattr(exc, "status_code", None)
                        is_retryable = status_code in {429, 500, 502, 503, 529} or status_code is None
                        if not is_retryable or net_attempt == 2:
                            raise
                        await asyncio.sleep((0.75 * (2**net_attempt)) + random.uniform(0.05, 0.25))

                try:
                    candidate_json = _strip_json_fences(raw_text)
                    parsed_obj = response_schema.model_validate_json(candidate_json)
                    latency_ms = max(1, int((time.perf_counter() - start) * 1000))
                    cost_usd = estimate_cost_usd(model, total_in, total_out)
                    await self._log_telemetry(
                        conn,
                        operation,
                        model,
                        prompt_id,
                        prompt_version,
                        total_in,
                        total_out,
                        cost_usd,
                        latency_ms,
                        True,
                    )
                    return StructuredCallResult(
                        parsed=parsed_obj,
                        model=model,
                        prompt_id=prompt_id,
                        prompt_version=prompt_version,
                        input_tokens=total_in,
                        output_tokens=total_out,
                        cost_usd=cost_usd,
                        cost_inr=cost_usd * self._settings.usd_to_inr,
                        latency_ms=latency_ms,
                    )
                except (ValidationError, json.JSONDecodeError) as exc:
                    last_err = exc
                    if repair_attempt == 2:
                        raise
                    messages.append({"role": "assistant", "content": raw_text})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"Your previous output failed JSON schema validation with:\n{exc}\n"
                                "Return ONLY corrected valid JSON matching the schema."
                            ),
                        }
                    )

            assert last_err is not None
            raise last_err
        except Exception:
            latency_ms = max(1, int((time.perf_counter() - start) * 1000))
            cost_usd = estimate_cost_usd(model, total_in, total_out)
            await self._log_telemetry(
                conn,
                operation,
                model,
                prompt_id,
                prompt_version,
                total_in,
                total_out,
                cost_usd,
                latency_ms,
                False,
            )
            raise
        finally:
            await client.close()
