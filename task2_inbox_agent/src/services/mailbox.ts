import { extractionFor, reviewFor } from "./review";
import { activeDraft } from "./draftService";
import { and, desc, eq, notInArray, count, sql } from "drizzle-orm";
import { inbox } from "@/db";
import { deliveries, emails, emailTriage } from "@/db/schema";
import { queue } from "@/schemas/inbox";
import type { ListQuery } from "@/schemas/ingestion";

const filters = {
  inbox: notInArray(emails.status, ["CLOSED", "FOLLOW_UP_PENDING"]),
  drafts: sql`exists (select 1 from drafts d where d.email_id = ${emails.id} and d.sent_at is null)`,
  review: eq(emails.status, "NEEDS_HUMAN_INPUT"),
  followups: eq(emails.status, "FOLLOW_UP_PENDING"),
  closed: eq(emails.status, "CLOSED"),
  all: undefined,
};

const summary = {
  id: emails.id, sender_name: emails.senderName, sender_email: emails.senderEmail,
  subject: emails.subject, status: emails.status, received_at: emails.receivedAt,
  category: emails.category, urgency: emails.urgency,
};

export function emailById(id: string) {
  const row = inbox().select({ ...summary, body: emails.body, thread_id: emails.threadId,
    sentiment: emails.sentiment, triage: emailTriage.result, kb_gap_flagged: emails.kbGapFlagged,
    injection_risk: emails.injectionRisk }).from(emails)
    .leftJoin(emailTriage, eq(emailTriage.emailId, emails.id)).where(eq(emails.id, id)).get();
  const review = reviewFor(id);
  return row && { ...row, deliveries:inbox().select().from(deliveries).where(eq(deliveries.emailId,id)).all(), draft:activeDraft(id), review, extraction:review ? extractionFor(review) : null };
}

export function mailbox({ view, status, category, urgency, q, page, limit }: ListQuery) {
  const db = inbox();
  const totals = Object.fromEntries(queue.options.map(key => [
    key, db.select({ n: count() }).from(emails).where(filters[key]).get()?.n ?? 0,
  ]));
  // instr treats user-entered % and _ as literal text.
  const where = and(filters[view], status && eq(emails.status, status),
    category && eq(emails.category, category), urgency && eq(emails.urgency, urgency),
    q ? sql`instr(lower(${emails.senderName} || char(10) || ${emails.senderEmail} ||
      char(10) || ${emails.subject} || char(10) || ${emails.body}), lower(${q})) > 0` : undefined);
  const total = db.select({ n: count() }).from(emails).where(where).get()?.n ?? 0;
  const pages = Math.max(1, Math.ceil(total / limit));
  const current = Math.min(page, pages);
  // Qualify the outer ID explicitly. In a single-table projection Drizzle otherwise
  // renders an unqualified "id" that SQLite resolves against draft_feedback.
  const rows = db.select({ ...summary,
    review_action: sql<string|null>`(select f.action from draft_feedback f where f.email_id = "emails"."id"
      order by f.created_at desc limit 1)`,
    preview: sql<string>`substr(${emails.body}, 1, 160)` })
    .from(emails).where(where).orderBy(desc(emails.receivedAt), desc(emails.id))
    .limit(limit).offset((current - 1) * limit).all();
  return { totals, rows, total, pages, page: current, limit };
}
