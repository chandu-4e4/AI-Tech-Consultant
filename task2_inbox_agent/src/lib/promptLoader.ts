import { readFileSync } from "node:fs";
import { join } from "node:path";
import { z } from "zod";

export type PromptId = "triage" | "kb_route" | "draft_reply" | "extract_learning" | "judge";
export function loadPrompt(id: PromptId, offline = false) {
  const version = id === "triage" && !offline ? "v2" : "v1";
  const text = readFileSync(join(process.cwd(), "prompts", id, version + ".md"), "utf8");
  const parts = /^---\r?\n([^\n]+)\r?\n---\r?\n([\s\S]+)$/.exec(text);
  if (!parts?.[1] || !parts[2]) throw new Error("Missing versioned prompt");
  const meta = z.strictObject({
    prompt_id: z.literal(id), version: z.literal(version), changelog: z.string().min(1),
    model_tier: z.literal(id === "triage" ? "fast" : "balanced"),
    schema_name: z.literal(id === "triage" ? "Triage" : id === "draft_reply" ? "ReplyComposition" : id === "extract_learning" ? "Learning" : id === "judge" ? "Grade" : "KnowledgeTool"),
  }).parse(JSON.parse(parts[1]));
  const [body, repair] = parts[2].split(/\r?\n---repair---\r?\n/);
  if (!body || !repair) throw new Error("Incomplete prompt");
  return { ...meta, body, repair };
}
