import { z } from "zod";
import { category } from "./inbox";

export const classification = z.strictObject({
  category,
  urgency: z.enum(["LOW", "MEDIUM", "HIGH", "CRITICAL"]),
  sentiment: z.enum(["POSITIVE", "NEUTRAL", "FRUSTRATED", "ANGRY"]),
  customer_intent: z.string().trim().min(1).max(500),
  summary: z.string().trim().min(1).max(800),
  confidence: z.enum(["HIGH", "MEDIUM", "LOW"]),
  next_action: z.string().trim().min(1).max(400),
  requires_kb_lookup: z.boolean(),
  requires_followup: z.boolean(),
  detected_injection_risk: z.boolean(),
});
export type Triage = z.infer<typeof classification>;
export const toolInput = z.strictObject({ question: z.string().trim().min(1).max(1000) });
export const toolName = z.enum(["lookup_knowledge_base", "ask_knowledge_brain"]);
export type Decision = { name: z.infer<typeof toolName>; input: z.infer<typeof toolInput> };

const source = z.object({
  chunk_id: z.string().min(1), article_id: z.string().nullable(),
  source_kind: z.enum(["ARTICLE_TEXT","IMAGE_CAPTION","EXPERT_KNOWLEDGE"]),
  title: z.string().min(1), url: z.string().nullable(), category: z.string(), folder: z.string(),
  image_urls: z.array(z.string()),
});
export const searchData = z.object({
  query: z.string(), hits: z.array(source.extend({ content: z.string(), score: z.number() })),
});
export const citation = source.extend({ snippet: z.string().trim().min(1), image_captions: z.array(z.string()) });
export const askData = z.object({
  question: z.string(), answered: z.boolean(), answer: z.string().trim().min(1),
  confidence: z.enum(["HIGH","MEDIUM","LOW","UNKNOWN"]),
  citations: z.array(citation), model_used: z.string(), prompt_version: z.string(),
});
export type Evidence = z.infer<typeof askData> & { tool: Decision["name"] };
export type Mode = "OFFLINE MOCK MODE" | "LIVE";
export type Trace = {
  model: string; prompt_id: string; version: string; mode: Mode;
  input_tokens: number; output_tokens: number; latency_ms: number;
  cost_usd: number | null; cost_inr: number | null; success: boolean;
};
export type TriageResult = {
  classification: Triage | null;
  knowledge: Evidence | null;
  review_reason: string | null;
  review_reasons?: string[];
  lookups?: {attempt:number;outcome:string;sources:string[];confidence?:string}[];
  coverage?: { requirement: string; evidence: Evidence | null }[];
  mode: Mode;
  calls: Trace[];
  processed_at: string;
};
