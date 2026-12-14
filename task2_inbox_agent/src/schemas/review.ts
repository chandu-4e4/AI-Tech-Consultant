import { z } from "zod";
import { emailId } from "./ingestion";

const reviewer = z.string().trim().regex(/^[\w.-]{1,64}$/).refine(id => !/\d{7}|sk-ant-|api.key|password|secret/i.test(id));
const subject = z.string().max(600).regex(/^[^\r\n]+$/).refine(s => !!s.trim());
const body = z.string().max(8000).refine(s => !!s.trim());
const base = { draft_id: emailId, reviewer, comments: z.string().trim().max(1000).default("") };
export const submission = z.discriminatedUnion("action", [
  z.strictObject({ ...base, action: z.literal("ACCEPT"), subject: subject.optional(), body: body.optional() }),
  z.strictObject({ ...base, action: z.literal("EDIT"), subject, body }),
  z.strictObject({ ...base, action: z.literal("REWRITE"), subject, body }),
  z.strictObject({ ...base, action: z.literal("REJECT"), comments: z.string().trim().min(1).max(1000) }),
]);
export const recheck = z.strictObject({ reviewer, attempt:z.int().positive() });
export const moderation = z.strictObject({ reviewer, version: z.int().positive() });
export const guidance = {
  FORMAL: "Use a formal tone.",
  WARM: "Use a warm tone.",
  CONCISE: "Use a concise tone.",
  FACT_CHECK: "Verify the disputed product details through Knowledge Brain before replying.",
  NONE: "",
};
export const extraction = z.strictObject({
  preference: z.enum(["FORMAL","WARM","CONCISE","FACT_CHECK","NONE"]),
  reason: z.enum(["GREETING","TONE","BREVITY","FACTUAL_GAP","NO_SIGNAL"]),
  confidence: z.enum(["LOW","MEDIUM","HIGH"]),
});
export type Extraction = z.infer<typeof extraction>;

export const grade = z.strictObject({accuracy:z.int().min(1).max(5),tone:z.int().min(1).max(5)});
