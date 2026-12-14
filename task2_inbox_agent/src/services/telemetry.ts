import { randomUUID } from "node:crypto";
import type { InboxDb } from "@/db";
import { llmTelemetry } from "@/db/schema";
import type { Trace } from "@/schemas/triage";

export function recordCalls(tx: Pick<InboxDb, "insert">, calls: Trace[]) {
  for (const call of calls) {
    tx.insert(llmTelemetry).values({
      id: randomUUID(), operation: call.prompt_id, model: call.model, promptId: call.prompt_id,
      promptVersion: call.version, executionMode: call.mode, inputTokens: call.input_tokens,
      outputTokens: call.output_tokens, latencyMs: call.latency_ms, success: call.success,
      costUsd: call.cost_usd ?? 0, costInr: call.cost_inr ?? 0,
      costBasis: call.mode === "OFFLINE MOCK MODE" ? "SIMULATED" :
        call.cost_usd === null ? "UNPRICED" : "ESTIMATED",
    }).run();
  }
}
