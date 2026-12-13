import { z } from "zod";

export const categories = [
  "how_to", "new_project", "refund", "complaint", "quote", "follow_up", "bug_report", "other",
] as const;
export const category = z.enum(categories);
export const statuses = [
  "RECEIVED", "TRIAGED", "DRAFT_READY", "NEEDS_HUMAN_INPUT", "SENT_UNCHANGED",
  "EDITED_AND_SENT", "REWRITTEN_AND_SENT", "AUTO_SENT", "FOLLOW_UP_PENDING", "CLOSED",
] as const;
export const emailStatus = z.enum(statuses);
export const queue = z.enum(["inbox", "drafts", "review", "followups", "closed"]);
export type Queue = z.infer<typeof queue>;
