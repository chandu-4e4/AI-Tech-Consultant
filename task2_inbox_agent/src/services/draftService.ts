import { eligible } from "./learning";
import { randomUUID } from "node:crypto";
import { and, desc, eq, isNull, lte, or } from "drizzle-orm";
import { inbox, type InboxDb } from "@/db";
import { drafts, emails, emailTriage } from "@/db/schema";
import { ClaudeRouter, Review } from "@/lib/claudeRouter";
import { settings, type Settings } from "@/lib/config";
import type { DraftMeta } from "@/schemas/draft";
import { classification } from "@/schemas/triage";
import { InputError } from "./ingestion";
import { appreciation, redact, unsafeContent } from "./offlineTriage";
import { knowledgeRequests, riskReasons } from "./requirements";
import { verifyEvidence } from "./draftEvidence";
import { assemble, validReply, wording } from "./replyComposer";
import { recordCalls } from "./telemetry";

function view(row: typeof drafts.$inferSelect) {
  return { id: row.id, email_id: row.emailId, body: row.originalDraft, created_at: row.createdAt,
    model: row.modelUsed, prompt_version: row.promptVersion, learning_ids_used: row.learningIdsUsed,
    ...row.metadata };
}
export function activeDraft(emailId: string, db = inbox()) {
  const row = db.select().from(drafts).where(and(eq(drafts.emailId, emailId), isNull(drafts.sentAt)))
    .orderBy(desc(drafts.createdAt)).get();
  return row ? view(row) : null;
}

function claim(id: string, db: InboxDb) {
  return db.transaction(tx => {
    const mail = tx.select().from(emails).where(eq(emails.id, id)).get();
    if (!mail) throw new InputError("Email not found.", 404);
    const triage = tx.select().from(emailTriage).where(eq(emailTriage.emailId, id)).get()?.result;
    const parsed = classification.safeParse(triage?.classification);
    if (!triage || !parsed.success || !["TRIAGED", "NEEDS_HUMAN_INPUT"].includes(mail.status) ||
        tx.select().from(drafts).where(eq(drafts.emailId, id)).get()) {
      throw new InputError("A classified email without an existing draft is required.", 409);
    }
    const raw = mail.subject + "\n" + mail.body;
    if (mail.injectionRisk || parsed.data.detected_injection_risk || triage.review_reason === "INJECTION_RISK" ||
        unsafeContent(raw) || unsafeContent(JSON.stringify(parsed.data))) {
      throw new InputError("Unsafe content requires manual review.", 409);
    }
    const owner = randomUUID();
    const now = Date.now();
    const updated = tx.update(emailTriage).set({ owner, expiresAt: now + 300000 }).where(and(
      eq(emailTriage.emailId, id), or(isNull(emailTriage.owner), lte(emailTriage.expiresAt, now)))).run();
    if (!updated.changes) throw new InputError("Draft generation already in progress.", 409);
    return { mail, owner, triage, c: parsed.data, raw };
  }, { behavior: "immediate" });
}

export async function generateDraft(id: string, db = inbox(), config: Settings = settings()) {
  const { mail, owner, triage, c, raw } = claim(id, db);
  const owned = and(eq(emailTriage.emailId, id), eq(emailTriage.owner, owner));
  const release = { owner: null, expiresAt: null };
  try {
    const router = new ClaudeRouter(config);
    const warnings = new Set([...(triage.review_reasons ?? []), ...riskReasons(raw, c)]);
    if (triage.review_reason) warnings.add(triage.review_reason);
    if (/\b(discounts?|coupons?|rebates?|chargebacks?|waive|credit notes?|bank transfers?|price match)\b/i.test(raw)) {
      warnings.add("FINANCIAL_RISK");
      warnings.add("FINANCIAL_AUTHORIZATION");
    }
    if (/\b(data breach|hacked|account takeover|security incident|legal action|lawsuit)\b/i.test(raw)) {
      warnings.add("SENSITIVE_REQUEST");
    }
    if (mail.status === "NEEDS_HUMAN_INPUT" && !warnings.size) warnings.add("HUMAN_REVIEW");
    if (mail.kbGapFlagged) warnings.add("KB_GAP");
    const mode = config.OFFLINE_MOCK_MODE ? "OFFLINE MOCK MODE" : "LIVE";
    if (mode !== triage.mode) warnings.add("MODE_MISMATCH");
    const thanks=config.OFFLINE_MOCK_MODE && c.category==="other" && !warnings.size &&
      !c.requires_kb_lookup && appreciation(raw);
    const parts = thanks ? [] : knowledgeRequests(redact(raw));
    const requirements = [...new Set([...parts, ...(triage.coverage ?? []).map(item => item.requirement)])];
    const needsEvidence = c.requires_kb_lookup || c.category === "how_to" || !!triage.coverage || !!triage.knowledge;
    const blocked = warnings.has("SENSITIVE_REQUEST") || warnings.has("FINANCIAL_RISK") || warnings.has("MODE_MISMATCH") ||
      warnings.has("URGENT_REVIEW") || warnings.has("LOW_CONFIDENCE");
    const verified = needsEvidence && !blocked
      ? await verifyEvidence(requirements, triage, config, warnings)
      : { citations: [], unanswered: requirements };
    if (needsEvidence && verified.unanswered.length) warnings.add("KB_GAP");
    const approved = config.INBOX_APPROVED_MEMORY_IDS.split(",").map(v => v.trim()).filter(Boolean);
    const active = eligible(db, c, approved);
    // Offline mode understands only exact tone preferences, never arbitrary memory text.
    const memories = config.OFFLINE_MOCK_MODE
      ? active.filter(m => /^use (?:a )?(warm|formal|concise) tone\.?$/i.test(m.rule)).slice(0, 1)
      : active;
    const tone = memories[0]?.rule.toLowerCase().match(/^use (?:a )?(warm|formal|concise) tone\.?$/)?.[1];
    const profile: Settings = tone === "warm" || tone === "formal" || tone === "concise" ? { ...config, INBOX_TONE: tone } : config;
    const menu = wording(c, verified.citations.map(s => s.snippet), warnings, profile);
    if(thanks) {
      const acknowledgment="We appreciate your kind feedback.";
      menu.closings=[acknowledgment];
      menu.mock.paragraphs=[acknowledgment];
    }
    const voice = { company: config.INBOX_COMPANY, tone: profile.INBOX_TONE, signOff: config.INBOX_SIGN_OFF };
    const context = {
      email: redact(raw), classification: c, requirements, voice,
      evidence: verified.citations.map(({ requirement, snippet }) => ({ requirement, snippet })),
      style: memories.map(m => redact(m.rule)), unanswered: verified.unanswered,
      openings: menu.openings, required: menu.required, closings: menu.closings,
    };
    let reply;
    let fallback = false;
    try {
      if (mode !== triage.mode && mode === "LIVE") throw new Review("MODE_MISMATCH");
      reply = await router.draft(context, menu.mock);
      if (!validReply(reply, menu)) throw new Review("UNSUPPORTED_CLAIM");
    } catch (error) {
      if (!(error instanceof Review)) throw error;
      warnings.add(error.message);
      fallback = true;
      verified.citations = [];
      verified.unanswered = requirements;
      reply = wording(c, [], warnings, config).mock;
      for (const trace of router.calls) trace.success = false;
    }
    const metadata: DraftMeta = {
      signature: config.INBOX_SIGN_OFF + "\n" + config.INBOX_COMPANY,
      subject: "Re: " + redact(mail.subject).replace(/^(re:\s*)+/i, "").replace(/[\r\n]+/g, " "),
      mode: fallback ? "LOCAL FALLBACK" : mode,
      review_status: warnings.size ? "NEEDS_HUMAN_INPUT" : "DRAFT_READY",
      ...verified, warnings: [...warnings], calls: router.calls,
    };
    const trace = router.calls[0];
    return db.transaction(tx => {
      const released = tx.update(emailTriage).set(release).where(owned).run();
      const changed = tx.update(emails).set({ status: metadata.review_status })
        .where(and(eq(emails.id, id), eq(emails.status, mail.status))).run();
      if (!released.changes || !changed.changes || tx.select().from(drafts).where(eq(drafts.emailId, id)).get()) {
        throw new InputError("Draft state changed. Refresh the email.", 409);
      }
      const row = tx.insert(drafts).values({ id: randomUUID(), emailId: id, metadata,
        originalDraft: assemble(reply, fallback ? config : profile), confidence: warnings.size ? "LOW" : c.confidence,
        modelUsed: fallback || !trace ? "LOCAL FALLBACK" : trace.model, promptVersion: trace?.version ?? "none",
        learningIdsUsed: fallback ? [] : memories.map(m => m.id),
      }).returning().get();
      recordCalls(tx, router.calls);
      return view(row);
    }, { behavior: "immediate" });
  } catch (error) {
    db.update(emailTriage).set(release).where(owned).run();
    throw error;
  }
}
