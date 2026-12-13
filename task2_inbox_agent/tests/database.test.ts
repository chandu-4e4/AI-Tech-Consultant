import { expect, test } from "vitest";
import { openInbox } from "@/db";
import { categoryAutonomy, drafts, emails, followUps } from "@/db/schema";

test("migration creates all seven tables and starts with no mail or enabled categories", () => {
  const db = openInbox(":memory:");
  try {
    const tables = db.$client.prepare("SELECT name FROM sqlite_master WHERE type='table'").pluck().all();
    expect(tables).toEqual(expect.arrayContaining(["emails", "drafts", "learning_memories",
      "category_autonomy", "autonomy_events", "follow_ups", "llm_telemetry"]));
    expect(db.select().from(emails).all()).toEqual([]);
    const categories = db.select().from(categoryAutonomy).all();
    expect(categories).toHaveLength(8);
    expect(categories.every(c => !c.autoSendEnabled && c.consecutiveUnchangedCount === 0)).toBe(true);
  } finally { db.$client.close(); }
});

test("orphan rows are rejected and email and draft defaults are safe", () => {
  const db = openInbox(":memory:");
  try {
    const followUp = { id: "f", emailId: "e", customerEmail: "unit@example.invalid", reason: "test", dueAt: "2030-01-01" };
    expect(() => db.insert(followUps).values(followUp).run()).toThrow();
    const row = db.insert(emails).values({ id: "e", threadId: "thread", senderName: "Unit",
      senderEmail: followUp.customerEmail, subject: "Test", body: "Fixture" }).returning().get();
    expect(row).toMatchObject({ status: "RECEIVED", injectionRisk: false, kbGapFlagged: false });
    expect(db.insert(followUps).values(followUp).returning().get().status).toBe("PENDING");
    const draft = db.insert(drafts).values({ id: "d", emailId: "e", originalDraft: "Unit test",
      confidence: "LOW", modelUsed: "mock", promptVersion: "test" }).returning().get();
    expect(draft).toMatchObject({ learningIdsUsed: [], auditStatus: "UNAUDITED", sentAt: null });
  } finally { db.$client.close(); }
});
