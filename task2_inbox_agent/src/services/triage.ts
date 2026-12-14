import { passage } from "./draftEvidence";
import { isRequiredFieldRequest, knowledgeQuery, knowledgeRequests, riskReasons, supported } from "./requirements";
import { recordCalls } from "./telemetry";
import { randomUUID } from "node:crypto";
import { and, asc, count, eq, gt, isNull, lte, or } from "drizzle-orm";
import { inbox, type InboxDb } from "@/db";
import { emails, emailTriage } from "@/db/schema";
import { settings, type Settings } from "@/lib/config";
import { ClaudeRouter, Review } from "@/lib/claudeRouter";
import { BrainClient } from "@/lib/kbClient";
import type { TriageResult } from "@/schemas/triage";
import { redact, unsafeContent } from "./offlineTriage";
import { InputError } from "./ingestion";

const concurrency = 2;
const batchSize = 10;
const leaseMs = 5 * 60_000;

function claim(db: InboxDb, id: string) {
  return db.transaction(tx => {
    const mail = tx.select().from(emails).where(eq(emails.id, id)).get();
    if (!mail) throw new InputError("Email not found.", 404);
    if (mail.status !== "RECEIVED") throw new InputError("Only received emails can be processed.", 409);
    const now = Date.now();
    const active = tx.select({ n: count() }).from(emailTriage).where(gt(emailTriage.expiresAt, now)).get();
    if (active && active.n >= concurrency) throw new InputError("Processing capacity reached. Try again shortly.", 409);
    const lease = { owner: randomUUID(), expiresAt: now + leaseMs };
    const acquired = tx.insert(emailTriage).values({ emailId: id, ...lease })
      .onConflictDoUpdate({ target: emailTriage.emailId, set: lease, setWhere: lte(emailTriage.expiresAt, now) }).run();
    if (!acquired.changes) throw new InputError("This email is already being processed.", 409);
    return { mail, owner: lease.owner };
  }, { behavior: "immediate" });
}

function finish(db: InboxDb, id: string, owner: string, result: TriageResult) {
  return db.transaction(tx => {
    const completed = tx.update(emailTriage).set({ result, owner: null, expiresAt: null })
      .where(and(eq(emailTriage.emailId, id), eq(emailTriage.owner, owner))).run();
    if (!completed.changes) throw new InputError("Processing claim expired.", 409);
    const c = result.classification;
    const saved = tx.update(emails).set({
      status: "TRIAGED", category: c?.category ?? null, urgency: c?.urgency ?? null,
      sentiment: c?.sentiment ?? null, kbCitations: result.coverage?.flatMap(item => item.evidence?.citations ?? []) ?? [],
      kbGapFlagged: !!c?.requires_kb_lookup && (!result.knowledge || !!result.coverage?.some(item => !item.evidence)),
      injectionRisk: c?.detected_injection_risk || result.review_reason === "INJECTION_RISK",
    }).where(and(eq(emails.id, id), eq(emails.status, "RECEIVED"))).run();
    if (!saved.changes) throw new InputError("The email state changed.", 409);
    if (result.review_reason) {
      tx.update(emails).set({ status: "NEEDS_HUMAN_INPUT" })
        .where(and(eq(emails.id, id), eq(emails.status, "TRIAGED"))).run();
    }
    recordCalls(tx, result.calls);
    return { id, status: result.review_reason ? "NEEDS_HUMAN_INPUT" : "TRIAGED", ...result };
  }, { behavior: "immediate" });
}

export async function processEmail(id: string, db = inbox(), config: Settings = settings()) {
  const { mail, owner } = claim(db, id);
  const router = new ClaudeRouter(config);
  const result: TriageResult = {
    classification: null, knowledge: null, review_reason: null, calls: router.calls,
    mode: config.OFFLINE_MOCK_MODE ? "OFFLINE MOCK MODE" : "LIVE", processed_at: "",
  };
  try {
    const raw = mail.subject + "\n" + mail.body;
    const text = redact(raw);
    if (mail.injectionRisk || unsafeContent(raw)) throw new Review("INJECTION_RISK");
    const c = await router.classify(text);
    result.classification = c;
    if (c.category === "how_to") c.requires_kb_lookup = true;
    if (c.detected_injection_risk || unsafeContent(c.customer_intent + " " + c.summary)) {
      throw new Review("INJECTION_RISK");
    }
    const reasons = riskReasons(raw, c);
    result.review_reasons = reasons;
    if (c.requires_kb_lookup && c.confidence === "LOW") {
      result.coverage = knowledgeRequests(text).map(requirement => ({ requirement, evidence: null }));
    }
    if (c.requires_kb_lookup && c.confidence !== "LOW") {
      const parts = knowledgeRequests(text);
      const client = new BrainClient(config.TASK1_BASE_URL, config.OFFLINE_MOCK_MODE);
      const coverage: NonNullable<TriageResult["coverage"]> = parts.map(requirement => ({ requirement, evidence: null }));
      result.coverage = coverage;
      const lookups:NonNullable<TriageResult["lookups"]>=[];
      result.lookups=lookups;
      // Two tool rounds keep worst-case retry time below the processing lease.
      for (const [i, item] of coverage.slice(0, 2).entries()) {
        const context = [text.split("\n")[0], i ? parts[0]?.slice(0, 130) : ""].filter(Boolean).join(" ");
        const subject = text.split("\n")[0]?.trim() ?? "";
        const query = config.OFFLINE_MOCK_MODE
          ? (parts.length === 1 && /^\w+$/.test(subject) ? text
            : knowledgeQuery(item.requirement.slice(0, 650), subject, i ? parts[0] : undefined))
          : parts.length === 1 ? c.customer_intent : item.requirement.slice(0, 650) + " " + context;
        try {
          const lookup=async (question:string)=>{
            const decision = await router.choose(question.replace(/\s+/g, " ").trim().slice(0, 1000));
            if (unsafeContent(decision.input.question)) throw new Review("INJECTION_RISK");
            decision.input.question = redact(decision.input.question);
            const evidence = await client.execute(decision);
            const sufficient=supported(item.requirement,evidence,parts.length===1);
            const ready=sufficient && evidence.citations.some(src=>passage(item.requirement,evidence,src,src.snippet));
            lookups.push({attempt:lookups.length+1,confidence:evidence.confidence,
              sources:evidence.citations.map(s=>s.title),outcome:ready?"PASSAGE_FOUND":sufficient?"NO_SAFE_PASSAGE":"UNSUPPORTED_REQUIREMENT"});
            if(sufficient && (!item.evidence || ready)){
              item.evidence=evidence;
              result.knowledge??=evidence;
              if(parts.length===1) result.knowledge=evidence;
            }
            return {ready,evidence};
          };
          const {ready,evidence}=await lookup(query);
          // One offline refinement via the subject, article title or same-article
          // limitation heading. Validate again against the original requirement.
          const cited=evidence.citations[0]?.title;
          const tokens=(s:string)=>s.toLowerCase().match(/\b\w{4,}\b/g)??[];
          const subjectFocused=subject && tokens(subject).length>=2 && cited &&
            !tokens(subject).some(w=>cited.toLowerCase().includes(w.replace(/s$/,"")));
          const title=client.refinement ?? (subjectFocused ? subject : cited);
          if(config.OFFLINE_MOCK_MODE && parts.length===1 && !ready && title &&
            !reasons.includes("FINANCIAL_RISK") && !isRequiredFieldRequest(item.requirement) &&
            title!==query && /^[\p{L}\p{N} »&'().,–-]{5,160}$/u.test(title) && !unsafeContent(title) &&
            title.toLowerCase().split(/\W+/).some(w=>w.length>3 && text.toLowerCase().includes(w))) {
            await lookup(title);
          }
        } catch (error) {
          lookups.push({attempt:lookups.length+1,outcome:client.failureReason??(error instanceof Review?error.message:"LOOKUP_ERROR"),sources:[]});
          if (!(error instanceof Review) || error.message !== "KB_GAP") throw error;
        }
      }
      if (coverage.some(item => !item.evidence)) {
        reasons.push("KB_GAP");
        if (coverage.length > 1 && !reasons.includes("MULTIPLE_INTENTS")) reasons.push("MULTIPLE_INTENTS");
      }
    }
  } catch (error) {
    (result.review_reasons ??= []).push(error instanceof Review ? error.message : "PROCESSING_ERROR");
    if (result.coverage?.some(item => !item.evidence)) result.review_reasons.push("KB_GAP");
  }
  result.review_reason = result.review_reasons?.[0] ?? null;
  result.processed_at = new Date().toISOString();
  return finish(db, id, owner, result);
}

export async function processPending(db = inbox(), config: Settings = settings()) {
  const pending = db.select({ id: emails.id }).from(emails)
    .leftJoin(emailTriage, eq(emailTriage.emailId, emails.id))
    .where(and(eq(emails.status, "RECEIVED"),
      or(isNull(emailTriage.emailId), lte(emailTriage.expiresAt, Date.now()))))
    .orderBy(asc(emails.receivedAt), asc(emails.id)).limit(batchSize).all();
  const stats = { triaged: 0, review: 0, skipped: 0, failed: 0 };
  async function worker() {
    for (let item = pending.shift(); item; item = pending.shift()) {
      try {
        const result = await processEmail(item.id, db, config);
        if (result.review_reason) stats.review++;
        else stats.triaged++;
      } catch (error) {
        if (error instanceof InputError && error.status === 409) stats.skipped++;
        else stats.failed++;
      }
    }
  }
  await Promise.all(Array.from({ length: concurrency }, worker));
  return stats;
}
