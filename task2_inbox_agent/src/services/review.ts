import { randomUUID } from "node:crypto";
import { and, eq } from "drizzle-orm";
import { inbox, type InboxDb } from "@/db";
import { drafts, emails, emailTriage, extractions, extractionHistory, feedback, learningMemories } from "@/db/schema";
import { settings, type Settings } from "@/lib/config";
import { ClaudeRouter, Review } from "@/lib/claudeRouter";
import { guidance, recheck, submission } from "@/schemas/review";
import { InputError, validate } from "./ingestion";
import { reset } from "./autonomy";
import { deliveries } from "@/db/schema";
import { contextFor, inferStyle, type Feedback } from "./learning";
import { normalized, ratio } from "./quality";
import { unsafeContent, redact } from "./offlineTriage";
import { gradeReview } from "./judge";
import { recordCalls } from "./telemetry";

function unsafe(text: string) {
  const value = text.normalize("NFKC").replace(/[\u200b-\u200f\ufeff]/g, "");
  return unsafeContent(value) || /[<>]|\b(?:password|secret|token|bearer|api.?key|credentials?)\b|[\w.+-]+@[\w.-]+|(?:\d[ -]?){7,}|https?:\/\/|(?:refund|discount|charge|payment|credit|transfer).{0,45}(?:authori[sz]ed|issued|approved|processed|granted|confirmed|applied|sent|guaranteed|credited|completed|on its way|will be)|(?:approve|authori[sz]|issue|grant|apply|process|promise|will|confirm|send|give|guarantee|applied|sent|credited)\w*.{0,45}(?:refund|discount|payment|credit|transfer)|\d+\s*%\s*off/is.test(value);
}

export function reviewFor(emailId: string, db = inbox()) {
  return db.select().from(feedback).where(eq(feedback.emailId,emailId)).get() ?? null;
}

const lease = 120_000;

export function canRetry(job: typeof extractions.$inferSelect) {
  return job.state === "FAILED" || (job.state === "RUNNING" && job.deadline <= Date.now());
}

const offlineVersion = "offline-style-v2";
function extractor(config:Settings) {
  return config.OFFLINE_MOCK_MODE || !config.ANTHROPIC_API_KEY ? offlineVersion : "claude-extract_learning-v1";
}
type Job = typeof extractions.$inferSelect;
function eligibleForRecheck(row:Feedback, job:Job) {
  return row.action !== "ACCEPT" && row.mode === "OFFLINE MOCK MODE" &&
    job.state === "COMPLETE" && job.outcome === "NO_SIGNAL" && job.extractor === null &&
    ![row.comments,row.originalBody,row.originalSubject,row.finalSubject ?? "",row.finalBody ?? ""].some(unsafe) &&
    !row.warnings.includes("INJECTION_RISK");
}

function present(row:Feedback, job:Job, history:(typeof extractionHistory.$inferSelect)[], candidate:string|null) {
  return {...job,history,candidate,retryable:canRetry(job),
    reevaluable:!candidate && eligibleForRecheck(row,job)};
}

export function extractionOverview(rows:Feedback[], db=inbox()) {
  const jobs=new Map(db.select().from(extractions).all().map(job=>[job.feedbackId,job]));
  const archived=new Map<string,(typeof extractionHistory.$inferSelect)[]>();
  for (const item of db.select().from(extractionHistory).orderBy(extractionHistory.attempt).all()) {
    const entries=archived.get(item.feedbackId) ?? [];
    entries.push(item);
    archived.set(item.feedbackId,entries);
  }
  const candidates=new Map(db.select({id:learningMemories.feedbackId,state:learningMemories.state})
    .from(learningMemories).all().map(m=>[m.id,m.state]));
  return rows.map(row=>{
    const job=jobs.get(row.id);
    return {row,info:job ? present(row,job,archived.get(row.id) ?? [],candidates.get(row.id) ?? null) : null};
  });
}

export function extractionFor(row:Feedback, db=inbox()) {
  const job = db.select().from(extractions).where(eq(extractions.feedbackId,row.id)).get();
  if (!job) return null;
  const history = db.select().from(extractionHistory).where(eq(extractionHistory.feedbackId,row.id))
    .orderBy(extractionHistory.attempt).all();
  const candidate = db.select({state:learningMemories.state}).from(learningMemories)
    .where(eq(learningMemories.feedbackId,row.id)).get();
  return present(row,job,history,candidate?.state ?? null);
}
export type ExtractionInfo = ReturnType<typeof extractionFor>;

export async function reevaluate(id:string, input:unknown, db=inbox(), config=settings()) {
  const { reviewer,attempt } = validate(recheck,input);
  const learning=await nextAttempt(id,attempt,db,{...config,OFFLINE_MOCK_MODE:true},reviewer);
  const row=db.select().from(feedback).where(eq(feedback.id,id)).get()!;
  return {learning,extraction:extractionFor(row,db)};
}

export async function retryExtraction(id:string, previous:number, db=inbox(), config=settings()) {
  return nextAttempt(id,previous,db,config);
}

async function nextAttempt(id:string, previous:number, db:InboxDb, config:Settings, reviewer?:string) {
  const claimed = db.transaction(tx => {
    const job = tx.select().from(extractions).where(eq(extractions.feedbackId,id)).get();
    const row = tx.select().from(feedback).where(eq(feedback.id,id)).get();
    if (!job || !row) throw new InputError("No extraction found.",404);
    const eligible = reviewer ? eligibleForRecheck(row,job) : canRetry(job);
    if (job.attempt !== previous || !eligible ||
        tx.select().from(learningMemories).where(eq(learningMemories.feedbackId,id)).get()) {
      throw new InputError("Refresh the review. Extraction is complete or already running.",409);
    }
    const execution = job.extractor===offlineVersion ? {...config,OFFLINE_MOCK_MODE:true} : config;
    tx.insert(extractionHistory).values({id:randomUUID(),feedbackId:id,attempt:previous,state:job.state,
      outcome:job.outcome,extractor:job.extractor,action:reviewer ? "REEVALUATE":"RETRY", reviewer:reviewer ?? null}).run();
    tx.update(extractions).set({ extractor:extractor(execution), attempt:previous+1, state:"RUNNING", outcome:null, deadline:Date.now()+lease })
      .where(eq(extractions.feedbackId,id)).run();
    return {row,context:job.context,execution};
  }, {behavior:"immediate"});
  return extract(claimed.row,claimed.context,db,claimed.execution,previous+1);
}

async function extract(row: Feedback, context: string, db: InboxDb, config: Settings, attempt: number) {
  const owned = and(eq(extractions.feedbackId,row.id),eq(extractions.attempt,attempt),eq(extractions.state,"RUNNING"));
  const router = new ClaudeRouter(config.ANTHROPIC_API_KEY ? config : { ...config, OFFLINE_MOCK_MODE:true });
  try {
    const signal = await router.learn({category:row.category, context, action:row.action,
      original:redact(row.originalBody), final:redact(row.finalBody ?? ""),
      originalSubject:redact(row.originalSubject), finalSubject:redact(row.finalSubject ?? ""),
      comments:redact(row.comments)},inferStyle(row));
    const outcome = signal.preference === "NONE" || signal.reason === "NO_SIGNAL" ? "NO_SIGNAL" : "PENDING";
    return db.transaction(tx => {
      if (!tx.update(extractions).set({state:"COMPLETE",outcome}).where(owned).run().changes) return "SUPERSEDED";
      recordCalls(tx,router.calls);
      if (outcome === "NO_SIGNAL") return outcome;
      const call = router.calls[0]!;
      const fact = signal.preference === "FACT_CHECK" || signal.reason === "FACTUAL_GAP";
      tx.insert(learningMemories).values({ id:randomUUID(), category:row.category, sourceDraftId:row.draftId,
        feedbackId:row.id, state:"PENDING", isActive:false, context, kind:fact ? "FACT_CHECK" : "STYLE",
        ruleSummary:fact ? guidance.FACT_CHECK : guidance[signal.preference], reason:signal.reason,
        model:call.model, promptVersion:call.version, mode:call.mode, confidence:signal.confidence,
        beforeSnippet:row.originalBody.slice(0,160), afterSnippet:row.finalBody?.slice(0,160) ?? "" }).run();
      return outcome;
    });
  } catch (error) {
    const outcome = error instanceof Review ? error.message : "EXTRACTION_FAILED";
    db.update(extractions).set({state:"FAILED",outcome}).where(owned).run();
    recordCalls(db,router.calls);
    return outcome;
  }
}

export async function review(emailId: string, input: unknown, db = inbox(), config = settings()) {
  const data = validate(submission,input);
  if (unsafe(data.reviewer)) throw new InputError("Invalid reviewer ID.");
  const reject = data.action === "REJECT";
  if (unsafe(data.comments) || (!reject && (unsafe(data.subject ?? "") || unsafe(data.body ?? "")))) {
    throw new InputError("Remove sensitive information, unsafe instructions or financial authorizations.");
  }
  const { row, context, c, meta } = db.transaction(tx => {
    const match = tx.select({ draft:drafts, mail:emails, result:emailTriage.result }).from(drafts)
      .innerJoin(emails,eq(emails.id,drafts.emailId)).leftJoin(emailTriage,eq(emailTriage.emailId,emails.id))
      .where(and(eq(drafts.emailId,emailId),eq(drafts.id,data.draft_id))).get();
    if (!match) throw new InputError("Draft not found.",404);
    const {draft,mail,result} = match;
    const meta = draft.metadata;
    const c = result?.classification;
    if (!reject && (mail.injectionRisk || c?.detected_injection_risk || meta?.warnings.includes("INJECTION_RISK"))) {
      throw new InputError("Flagged instructions cannot be approved.",409);
    }
    if (tx.select().from(deliveries).where(and(eq(deliveries.draftId,draft.id),eq(deliveries.mode,"LIVE"),eq(deliveries.state,"IN_FLIGHT"))).get() || draft.sentAt || draft.humanAction || !meta || !c || !["DRAFT_READY","NEEDS_HUMAN_INPUT"].includes(mail.status) ||
        tx.select().from(feedback).where(eq(feedback.draftId,draft.id)).get()) {
      throw new InputError("Draft already reviewed or ineligible.",409);
    }
    const finalSubject = reject ? null : data.subject ?? meta.subject;
    const finalBody = reject ? null : data.body ?? draft.originalDraft;
    const signature = meta.signature ?? config.INBOX_SIGN_OFF + "\n" + config.INBOX_COMPANY;
    const pair = (subject:string,body:string) => normalized(subject) + "\n" + normalized(body, signature);
    const original = pair(meta.subject,draft.originalDraft);
    const final = reject ? null : pair(finalSubject!, finalBody!);
    if (!reject && (unsafe(finalBody!) || unsafe(finalSubject!) || !normalized(finalBody!,signature).trim())) {
      throw new InputError("A safe, substantive response is required.");
    }
    if (data.action === "ACCEPT" && original !== final) throw new InputError("Changed text requires Edit or Rewrite.");
    if (!reject && data.action !== "ACCEPT" && original === final) throw new InputError("No substantive changes. Use Accept.");
    if (data.action === "REWRITE" && normalized(finalBody!,signature) === normalized(draft.originalDraft,signature))
      throw new InputError("Write a distinct reply body.");
    const row = tx.insert(feedback).values({ id:randomUUID(), draftId:draft.id,emailId, reviewer:data.reviewer,
      originalSubject:meta.subject, originalBody:draft.originalDraft, finalBody, finalSubject,
      action:data.action, comments:data.comments, model:draft.modelUsed, mode:meta.mode, category:c.category,
      warnings:meta.warnings, memoryIds:draft.learningIdsUsed, promptVersion:draft.promptVersion,
      distance:final === null ? null : ratio(original, final) }).returning().get();
    if (meta.mode==="LIVE" && data.action!=="ACCEPT") reset(tx,c.category,"Human "+data.action+" / "+row.id);
    const context = contextFor(c);
    const skip = row.action === "ACCEPT" || unsafe(row.originalBody) || unsafe(row.originalSubject);
    if (!skip) tx.insert(extractions).values({feedbackId:row.id,context,extractor:extractor(config),attempt:1,state:"RUNNING",deadline:Date.now()+lease}).run();
    return { row, context:skip ? null : context, c, meta };
  }, {behavior:"immediate"});
  // A failed or unavailable extractor cannot undo a human decision.
  const [learning] = await Promise.all([
    context ? extract(row,context,db,config,1).catch(() => "EXTRACTION_FAILED") : "SKIPPED",
    gradeReview(db,config,row,c,meta).catch(()=>undefined),
  ]);
  return { feedback:row, learning, extraction:extractionFor(row,db) };
}
