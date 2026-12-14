import { randomUUID, timingSafeEqual } from "node:crypto";
import { and, desc, eq, sql } from "drizzle-orm";
import type { InboxDb } from "@/db";
import { categoryAutonomy as states, autonomyEvents as events, deliveries, drafts, emails } from "@/db/schema";
import type { Settings } from "@/lib/config";
import type { TriageResult } from "@/schemas/triage";
import { unsafeContent } from "./offlineTriage";
import { InputError } from "./ingestion";

export type Category = typeof states.$inferSelect.category;
type State = typeof states.$inferSelect;
type Store = Pick<InboxDb,"select"|"insert"|"update">;
export const threshold = 20;
export const now = () => new Date().toISOString();

export function liveReady(c:Settings) {
  if (c.OFFLINE_MOCK_MODE || !c.INBOX_REAL_DELIVERY || !c.INBOX_DELIVERY_TOKEN ||
      !c.INBOX_OPERATOR_KEY || c.INBOX_OPERATOR_KEY.length < 24 || !c.INBOX_DELIVERY_URL) return false;
  try {
    const url = new URL(c.INBOX_DELIVERY_URL);
    return url.protocol==="https:" && !url.username && !url.password && !url.hash && !url.search;
  } catch {return false;}
}

export function authorize(c:Settings,key:string|null) {
  const expected=Buffer.from(c.INBOX_OPERATOR_KEY ?? "");
  const supplied=Buffer.from(key ?? "");
  if (expected.length<24 || expected.length!==supplied.length || !timingSafeEqual(expected,supplied)) {
    throw new InputError("Operator authorization required.",403);
  }
}
export function state(db:Store, category:Category) {
  return db.select().from(states).where(eq(states.category,category)).get()!;
}
export function event(db:Store,category:Category,eventType:typeof events.$inferInsert.eventType,reason:string) {
  db.insert(events).values({id:randomUUID(),category,eventType,reason}).run();
}
export function reset(db:Store,category:Category,reason:string,force=false) {
  const s=state(db,category);
  if (!force && !s.autoSendEnabled && !s.consecutiveUnchangedCount &&
      !db.select().from(deliveries).where(and(eq(deliveries.category,category),eq(deliveries.state,"IN_FLIGHT"),eq(deliveries.mode,"LIVE"))).get()) return;
  db.update(states).set({autoSendEnabled:false,consecutiveUnchangedCount:0,lastRevokedReason:reason,
    revision:s.revision+1,updatedAt:now()}).where(eq(states.category,category)).run();
  event(db,category,force || s.autoSendEnabled || s.consecutiveUnchangedCount>=threshold ? "REVOKED":"STREAK_RESET",reason);
}

export function active(s:State,c:Settings) {
  return liveReady(c) && c.INBOX_AUTONOMY && !s.stopped && s.consecutiveUnchangedCount>=threshold && s.autoSendEnabled;
}
export function change(db:InboxDb,c:Settings,category:Category|"all",action:"stop"|"resume"|"enable"|"revoke",actor:string,revision?:number) {
  db.transaction(tx=>{
    if(category==="all") {
      if(action!=="stop" && action!=="resume") throw new InputError("Invalid global action");
      for(const s of tx.select().from(states).all()) {
        if (action==="stop") reset(tx,s.category,"Emergency stop by "+actor,true);
        else if (!s.stopped) throw new InputError("Already running.",409);
        tx.update(states).set({stopped:action==="stop",autoSendEnabled:false,updatedAt:now()})
          .where(eq(states.category,s.category)).run();
        if (action==="resume") event(tx,s.category,"STREAK_RESET","Resumed disabled by "+actor);
      }
      return;
    }
    if(action==="revoke") return reset(tx,category,"Manual disable by "+actor,true);
    const s=state(tx,category);
    if(action!=="enable" || s.stopped || !liveReady(c) || !c.INBOX_AUTONOMY || s.autoSendEnabled ||
      s.revision!==revision || s.consecutiveUnchangedCount<threshold) throw new InputError("Not eligible or stale authorization.",409);
    tx.update(states).set({autoSendEnabled:true,revision:s.revision+1,updatedAt:now()}).where(eq(states.category,category)).run();
    event(tx,category,"GRADUATED","Authorized by "+actor);
  },{behavior:"immediate"});
}

export function safeForAutonomy(mail:typeof emails.$inferSelect, draft:typeof drafts.$inferSelect, result:TriageResult|null) {
  const c=result?.classification, meta=draft.metadata;
  if (!c || !meta || result.mode!=="LIVE" || meta.mode!=="LIVE" || mail.status!=="DRAFT_READY" ||
    meta.review_status!=="DRAFT_READY" || c.category!==mail.category || ["refund","complaint","other"].includes(c.category) ||
    c.confidence!=="HIGH" || draft.confidence!=="HIGH" || c.detected_injection_risk || mail.injectionRisk ||
    mail.kbGapFlagged || result.review_reason || result.review_reasons?.length || meta.warnings.length || meta.unanswered.length ||
    ["HIGH","CRITICAL"].includes(c.urgency) || ["ANGRY","FRUSTRATED"].includes(c.sentiment)) return false;
  if(c.requires_followup || mail.threadId!==mail.id) return false;
  const raw=[mail.subject,mail.body,meta.subject,draft.originalDraft].join("\n").normalize("NFKC").replace(/[\u200b-\u200f\ufeff]/g,"");
  if(unsafeContent(raw) || /[$€£₹]|\b(refund\w*|payments?|charges?|charged|chargebacks?|transactions?|payouts?|credit|invoices?|bank|billing|discounts?|financial|legal|lawsuit|lawyer|liability|contract|breach|security|vulnerabilit\w*|malware|suspicious|phishing|hacked|fraud|unauthori[sz]ed|password|credentials?|urgent|asap|immediately|critical|outage|disputes?)\b/i.test(raw)) return false;
  if(c.requires_kb_lookup || c.category==="how_to") {
    if (!result.coverage?.length || !meta.citations.length || !result.knowledge?.answered) return false;
    return result.coverage.every(part=>part.evidence?.answered && part.evidence.confidence==="HIGH" &&
      meta.citations.some(src=>src.requirement===part.requirement && !!src.snippet.trim() &&
        part.evidence?.citations.some(ref=>ref.chunk_id===src.chunk_id && ref.article_id===src.article_id)));
  }
  return true;
}

export function overview(db:InboxDb,c:Settings) {
  const rows=db.select().from(states).all();
  const simulated=db.select({category:deliveries.category,n:sql<number>`count(*)`})
    .from(deliveries).where(eq(deliveries.state,"SIMULATED")).groupBy(deliveries.category).all();
  return {threshold,live:liveReady(c),configured:c.INBOX_AUTONOMY,stopped:rows.some(s=>s.stopped),
    categories:rows.map(s=>({...s,simulated:simulated.find(t=>t.category===s.category)?.n ?? 0,
      status:active(s,c)?"ACTIVE":s.stopped?"STOPPED":s.consecutiveUnchangedCount>=threshold?"ELIGIBLE":s.lastRevokedReason?"REVOKED":"DISABLED"})),
    events:db.select().from(events).orderBy(desc(events.createdAt)).limit(100).all(),
    deliveries:db.select().from(deliveries).orderBy(desc(deliveries.createdAt)).limit(100).all()};
}
