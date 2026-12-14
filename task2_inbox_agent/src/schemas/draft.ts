import { z } from "zod";
import type { citation, Trace, Mode } from "./triage";

// Claude composes a draft from this message's approved text. No model-provided URLs or IDs.
export const composition = z.strictObject({
  opening: z.string().trim().min(1).max(250),
  paragraphs: z.array(z.string().trim().min(1).max(900)).min(1).max(5),
});
export type Composition = z.infer<typeof composition>;
export type DraftMeta = {
  subject: string;
  signature?: string;
  mode: Mode | "LOCAL FALLBACK";
  review_status: "DRAFT_READY" | "NEEDS_HUMAN_INPUT";
  citations: (z.infer<typeof citation> & { requirement: string })[];
  unanswered: string[];
  warnings: string[];
  calls: Trace[];
};
