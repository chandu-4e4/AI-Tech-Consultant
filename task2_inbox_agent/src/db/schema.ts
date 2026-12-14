import { sql } from "drizzle-orm";
import { check, index, integer, real, sqliteTable, text } from "drizzle-orm/sqlite-core";
import { categories, statuses } from "../schemas/inbox";

const id = () => text("id").primaryKey().notNull();
const timestamp = (name = "created_at") =>
  text(name).notNull().default(sql`(strftime('%Y-%m-%dT%H:%M:%fZ','now'))`);
const flag = (name: string) => integer(name, { mode: "boolean" }).notNull().default(false);
const count = (name: string) => integer(name).notNull().default(0);

export const emails = sqliteTable("emails", {
  id: id(),
  threadId: text("thread_id").notNull(),
  senderName: text("sender_name").notNull(),
  senderEmail: text("sender_email").notNull(),
  subject: text("subject").notNull(),
  body: text("body").notNull(),
  category: text("category", { enum: categories }),
  urgency: text("urgency", { enum: ["LOW", "MEDIUM", "HIGH", "CRITICAL"] }),
  sentiment: text("sentiment", { enum: ["POSITIVE", "NEUTRAL", "FRUSTRATED", "ANGRY"] }),
  status: text("status", { enum: statuses }).notNull().default("RECEIVED"),
  kbCitations: text("kb_citations_json", { mode: "json" }).$type<unknown[]>(),
  kbGapFlagged: flag("kb_gap_flagged"),
  injectionRisk: flag("injection_risk"),
  receivedAt: timestamp("received_at"),
}, t => [
  index("queue_time").on(t.status, t.receivedAt),
  index("email_thread").on(t.threadId),
]);

export const drafts = sqliteTable("drafts", {
  id: id(),
  emailId: text("email_id").notNull().references(() => emails.id),
  metadata: text("metadata_json", { mode: "json" }).$type<import("../schemas/draft").DraftMeta>(),
  originalDraft: text("original_draft").notNull(),
  finalSentText: text("final_sent_text"),
  humanAction: text("human_action", { enum: ["SENT_UNCHANGED", "EDITED", "REWRITTEN", "AUTO_SENT"] }),
  editDistanceRatio: real("edit_distance_ratio"),
  confidence: text("confidence", { enum: ["HIGH", "MEDIUM", "LOW"] }).notNull(),
  modelUsed: text("model_used").notNull(),
  promptVersion: text("prompt_version").notNull(),
  learningIdsUsed: text("learning_ids_used_json", { mode: "json" }).$type<string[]>().notNull().default([]),
  auditStatus: text("audit_status", { enum: ["UNAUDITED", "GOOD", "FLAGGED_BAD"] }).notNull().default("UNAUDITED"),
  createdAt: timestamp(),
  sentAt: text("sent_at"),
}, t => [index("draft_email").on(t.emailId)]);

export const learningMemories = sqliteTable("learning_memories", {
  id: id(),
  category: text("category", { enum: categories }).notNull(),
  sourceDraftId: text("source_draft_id").notNull().references(() => drafts.id),
  ruleSummary: text("rule_summary").notNull(),
  beforeSnippet: text("before_snippet").notNull(),
  afterSnippet: text("after_snippet").notNull(),
  version: integer("version").notNull().default(1),
  isActive: integer("is_active", { mode: "boolean" }).notNull().default(true),
  createdAt: timestamp(),
  deactivatedAt: text("deactivated_at"),
});

export const categoryAutonomy = sqliteTable("category_autonomy", {
  category: text("category", { enum: categories }).primaryKey().notNull(),
  consecutiveUnchangedCount: count("consecutive_unchanged_count"),
  totalSent: count("total_sent"),
  totalEdited: count("total_edited"),
  autoSendEnabled: flag("auto_send_enabled"),
  lastRevokedReason: text("last_revoked_reason"),
  updatedAt: timestamp("updated_at"),
}, t => [check("nonnegative_streak", sql`${t.consecutiveUnchangedCount} >= 0`)]);

export const autonomyEvents = sqliteTable("autonomy_events", {
  id: id(),
  category: text("category", { enum: categories }).notNull(),
  eventType: text("event_type", { enum: ["STREAK_INCREMENT", "STREAK_RESET", "GRADUATED", "REVOKED"] }).notNull(),
  reason: text("reason").notNull(),
  createdAt: timestamp(),
});

export const followUps = sqliteTable("follow_ups", {
  id: id(),
  emailId: text("email_id").notNull().references(() => emails.id),
  customerEmail: text("customer_email").notNull(),
  reason: text("reason").notNull(),
  dueAt: text("due_at").notNull(),
  status: text("status", { enum: ["PENDING", "DONE", "SNOOZED"] }).notNull().default("PENDING"),
}, t => [index("follow_up_due").on(t.status, t.dueAt)]);

export const llmTelemetry = sqliteTable("llm_telemetry", {
  id: id(),
  operation: text("operation").notNull(),
  model: text("model").notNull(),
  promptId: text("prompt_id").notNull(),
  promptVersion: text("prompt_version").notNull(),
  inputTokens: count("input_tokens"),
  outputTokens: count("output_tokens"),
  costUsd: real("cost_usd").notNull().default(0),
  costInr: real("cost_inr").notNull().default(0),
  latencyMs: integer("latency_ms").notNull(),
  success: integer("success", { mode: "boolean" }).notNull(),
  costBasis: text("cost_basis").notNull().default("UNVERIFIED"),
  executionMode: text("execution_mode", { enum: ["OFFLINE MOCK MODE", "LIVE"] }).notNull(),
  createdAt: timestamp(),
});

// A claim exists only while work is active. Completion keeps the result for audit.
export const emailTriage = sqliteTable("email_triage", {
  emailId: text("email_id").primaryKey().notNull().references(() => emails.id),
  owner: text("owner"),
  expiresAt: integer("expires_at"),
  result: text("result_json", { mode: "json" }).$type<import("../schemas/triage").TriageResult>(),
});
