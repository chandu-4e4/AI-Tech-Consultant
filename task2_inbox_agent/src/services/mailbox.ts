import { and, desc, eq, like, or, notInArray, count } from "drizzle-orm";
import { inbox } from "@/db";
import { emails } from "@/db/schema";
import type { Queue } from "@/schemas/inbox";

export function mailbox(view: Queue, term: string) {
  const db = inbox();
  const filters = {
    inbox: notInArray(emails.status, ["CLOSED", "FOLLOW_UP_PENDING"]),
    drafts: eq(emails.status, "DRAFT_READY"),
    review: eq(emails.status, "NEEDS_HUMAN_INPUT"),
    followups: eq(emails.status, "FOLLOW_UP_PENDING"),
    closed: eq(emails.status, "CLOSED"),
  };
  const totals = {} as Record<Queue, number>;
  for (const key of Object.keys(filters) as Queue[]) {
    totals[key] = db.select({ n: count() }).from(emails).where(filters[key]).get()?.n ?? 0;
  }
  const pattern = "%" + term + "%";
  const rows = db.select().from(emails).where(and(filters[view], term ? or(
    like(emails.senderName, pattern), like(emails.senderEmail, pattern), like(emails.subject, pattern),
  ) : undefined)).orderBy(desc(emails.receivedAt)).limit(50).all();
  return { totals, rows };
}
