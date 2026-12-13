import { z } from "zod";
import { category, emailStatus, queue } from "./inbox";

export const maxBytes = 2 * 1024 * 1024;
export const maxRows = 500;
const line = (max: number) => z.string().trim().min(1).max(max).regex(/^[^\r\n\0]+$/);
export const incoming = z.strictObject({
  sender_name: line(120),
  sender_email: z.string().trim().max(254).toLowerCase().pipe(z.email()),
  subject: line(500),
  body: z.string().max(50000).refine(value => !!value.trim() && !value.includes("\0"))
    .transform(value => value.replace(/\r\n?/g, "\n")),
  received_at: z.iso.datetime({ offset: true }).refine(value => Number.isFinite(Date.parse(value)))
    .transform(value => new Date(value).toISOString()),
});
export type Incoming = z.output<typeof incoming>;
export const columns = incoming.keyof().options;
export const recordList = z.array(z.unknown()).min(1).max(maxRows);
export const emailId = z.string().regex(/^[a-zA-Z0-9_-]{1,100}$/);
export const listQuery = z.object({
  view: z.enum([...queue.options, "all"]).default("all"),
  q: z.string().trim().max(160).default(""),
  status: emailStatus.optional(),
  category: category.optional(),
  urgency: z.enum(["LOW","MEDIUM","HIGH","CRITICAL"]).optional(),
  page: z.coerce.number().int().min(1).max(1000000).default(1),
  limit: z.coerce.number().int().min(1).max(100).default(20),
});
export type ListQuery = z.output<typeof listQuery>;

export const resultSchema = z.object({
  imported: z.number(), duplicates: z.number(), invalid: z.number(),
  issues: z.array(z.object({ row: z.number(), message: z.string() })),
  id: z.string().optional(),
});
export type ImportResult = z.infer<typeof resultSchema>;
