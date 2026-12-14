import { composition, type Composition } from "@/schemas/draft";
import { grade, extraction, type Extraction } from "@/schemas/review";
import Anthropic from "@anthropic-ai/sdk";
import { z } from "zod";
import type { Settings } from "./config";
import { loadPrompt, type PromptId } from "./promptLoader";
import { classification, toolInput, toolName, type Trace, type Triage, type Decision } from "@/schemas/triage";
import { offlineTriage } from "@/services/offlineTriage";

export class Review extends Error {}
const delay = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

function rates(model: string): [number, number] | undefined {
  // Standard uncached USD per million tokens. Unknown model rates stay unpriced.
  if (/^claude-haiku-4-5(-\d{8})?$/.test(model)) return [1, 5];
  if (/^claude-sonnet-4-[56](-\d{8})?$/.test(model)) return [3, 15];
}

function tool(name: string, schema: z.ZodObject, description: string): Anthropic.Tool {
  const json = z.toJSONSchema(schema, { target: "draft-7" });
  delete json.$schema;
  return { name, description, input_schema: { ...json, type: "object" } };
}

const decision = z.strictObject({ name: toolName, input: toolInput });
const classify = z.strictObject({ name: z.literal("classify_email"), input: classification });

export class ClaudeRouter {
  readonly calls: Trace[] = [];
  constructor(private readonly config: Settings) {}

  async classify(text: string): Promise<Triage> {
    return (await this.run("triage", text, classify, () => ({
      name: "classify_email", input: offlineTriage(text),
    }))).input;
  }

  async choose(question: string): Promise<Decision> {
    return this.run("kb_route", question, decision, () => ({
      name: "lookup_knowledge_base", input: { question },
    }));
  }

  async grade(context: Record<string, unknown>) {
    const schema = z.strictObject({name:z.literal("grade_draft"),input:grade});
    return (await this.run("judge",context,schema,()=>{ throw new Review("NO_OFFLINE_SCORE"); })).input;
  }

  async learn(context: Record<string, unknown>, mock: Extraction) {
    const schema = z.strictObject({ name: z.literal("propose_learning"), input: extraction });
    return (await this.run("extract_learning", context, schema, () => ({
      name: "propose_learning", input: mock,
    }))).input;
  }

  async draft(context: Record<string, unknown>, mock: Composition) {
    const schema = z.strictObject({ name: z.literal("compose_reply"), input: composition });
    return (await this.run("draft_reply", context, schema, () => ({
      name: "compose_reply", input: mock,
    }))).input;
  }

  private async run<T>(id: PromptId, text: string | Record<string, unknown>, schema: z.ZodType<T>, mock: () => unknown): Promise<T> {
    const prompt = loadPrompt(id, this.config.OFFLINE_MOCK_MODE);
    const offline = this.config.OFFLINE_MOCK_MODE;
    const model = prompt.model_tier === "fast" ? this.config.CLAUDE_FAST_MODEL : this.config.CLAUDE_BALANCED_MODEL;
    const start = performance.now();
    const trace: Trace = {
      model: offline ? "OFFLINE MOCK MODE" : model, prompt_id: id, version: prompt.version,
      mode: offline ? "OFFLINE MOCK MODE" : "LIVE", input_tokens: 0, output_tokens: 0,
      latency_ms: 0, cost_usd: 0, cost_inr: 0, success: false,
    };
    try {
      if (offline) {
        const value = schema.parse(mock());
        trace.success = true;
        return value;
      }
      if (!this.config.ANTHROPIC_API_KEY) throw new Review("MISSING_CREDENTIALS");
      const client = new Anthropic({ apiKey: this.config.ANTHROPIC_API_KEY, maxRetries: 0, timeout: 15000 });
      const tools = id === "judge" ? [tool("grade_draft", grade, "Rate an unsent draft against its evidence.")]
        : id === "extract_learning" ? [tool("propose_learning", extraction, "Suggest one pending review preference.")]
        : id === "draft_reply"
        ? [tool("compose_reply", composition, "Compose a private, unsent reply for review.")]
        : id === "triage"
        ? [tool("classify_email", classification, "Record an internal classification only.")]
        : [tool("lookup_knowledge_base", toolInput, "Search documentation and verify the answer."),
           tool("ask_knowledge_brain", toolInput, "Ask for an answer with verified citations.")];
      const data = JSON.stringify(text).replaceAll("<", "&lt;").replaceAll(">", "&gt;");
      let repair = false;
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          const message = await client.messages.create({
            model, max_tokens: 1200, system: prompt.body + (repair ? "\n" + prompt.repair : ""),
            messages: [{ role: "user", content: "<customer_email>" + data + "</customer_email>" }],
            tools, tool_choice: { type: "any", disable_parallel_tool_use: true },
          });
          if (!Array.isArray(message?.content) || !z.strictObject({
            input: z.number().int().nonnegative(), output: z.number().int().nonnegative(),
          }).safeParse({ input: message?.usage?.input_tokens, output: message?.usage?.output_tokens }).success) {
            repair = true;
            continue;
          }
          trace.input_tokens += message.usage.input_tokens;
          trace.output_tokens += message.usage.output_tokens;
          const calls = message.content.filter(block => block?.type === "tool_use");
          const call = calls[0];
          const parsed = schema.safeParse(call && { name: call.name, input: call.input });
          if (message.stop_reason === "tool_use" && calls.length === 1 && parsed.success) {
            trace.success = true;
            return parsed.data;
          }
          repair = true;
        } catch (error) {
          const status = error instanceof Anthropic.APIError ? error.status : undefined;
          const retry = error instanceof Anthropic.APIConnectionError || status === 429 || (status ?? 0) >= 500;
          if (!retry || attempt === 2) throw new Review(status === 429 ? "RATE_LIMITED" : "LLM_ERROR");
          await delay(250 * 2 ** attempt);
        }
      }
      throw new Review("SCHEMA_VALIDATION_FAILED");
    } finally {
      trace.latency_ms = Math.round(performance.now() - start);
      if (!offline) {
        const price = rates(model);
        trace.cost_usd = price ? (trace.input_tokens * price[0] + trace.output_tokens * price[1]) / 1e6 : null;
        trace.cost_inr = trace.cost_usd === null ? null : trace.cost_usd * this.config.USD_TO_INR;
      }
      this.calls.push(trace);
    }
  }
}
