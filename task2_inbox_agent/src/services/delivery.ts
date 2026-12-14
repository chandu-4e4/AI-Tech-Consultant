import { randomUUID } from "node:crypto";
import { and, eq, lt } from "drizzle-orm";
import type { InboxDb } from "@/db";
import { categoryAutonomy, deliveries, drafts, emails, emailTriage, feedback, grades } from "@/db/schema";
import { gateway, simulation, type Adapter, type Envelope, type Result } from "@/lib/deliveryAdapter";
import type { Settings } from "@/lib/config";
import { active, event, liveReady, now, reset, safeForAutonomy, state, threshold } from "./autonomy";
import { InputError } from "./ingestion";
import { normalized } from "./quality";

function conflict(message:string):never {throw new InputError(message,409);}
type Request = {emailId:string;draftId:string;actor:string;mode:Adapter["mode"];automatic?:boolean};

export function recover(db:InboxDb) {
  db.transaction(tx=>{
    const expired=tx.update(deliveries).set({state:"UNKNOWN",detail:"Interrupted. Verify with provider.",updatedAt:now()})
      .where(and(eq(deliveries.state,"IN_FLIGHT"),lt(deliveries.createdAt,new Date(Date.now()-90000).toISOString()))).returning().all();
    for(const r of expired) if(r.mode==="LIVE") reset(tx,r.category,"Interrupted delivery",true);
  },{behavior:"immediate"});
}

export async function deliver(db:InboxDb,c:Settings,req:Request,adapter:Adapter=req.mode==="LIVE"?gateway(c):simulation) {
  const live=req.mode==="LIVE";
  if(adapter.mode!==req.mode || (live && !liveReady(c))) conflict("Delivery disabled.");
  recover(db);
  const claim=db.transaction(tx=>{
    const draft=tx.select().from(drafts).where(eq(drafts.id,req.draftId)).get();
    const mail=tx.select().from(emails).where(eq(emails.id,req.emailId)).get();
    if(!draft || !mail || draft.emailId!==mail.id) throw new InputError("Draft not found.",404);
    const meta=draft.metadata;
    const category=mail.category;
    const result=tx.select().from(emailTriage).where(eq(emailTriage.emailId,mail.id)).get()?.result;
    if(!category || !meta || !result || draft.sentAt || draft.humanAction ||
        !["DRAFT_READY","NEEDS_HUMAN_INPUT"].includes(mail.status)) conflict("Draft unavailable.");
    const s=state(tx,category);
    if(s.stopped || (live && (meta.mode!=="LIVE" || result.mode!=="LIVE"))) conflict("Stopped or incompatible execution mode.");
    const human=tx.select().from(feedback).where(eq(feedback.draftId,draft.id)).get();
    const grade=human && tx.select().from(grades).where(eq(grades.feedbackId,human.id)).get();
    const safe=safeForAutonomy(mail,draft,result) && (!grade || Math.min(grade.accuracy,grade.tone)>=4);
    if(req.automatic) {
      if(!live || !active(s,c) || !safe || human) conflict("Automatic delivery prohibited.");
    } else if(!human || human.action==="REJECT" || !human.finalBody || !human.finalSubject ||
        human.emailId!==mail.id || human.category!==category || (live && human.mode!=="LIVE")) conflict("Human approval required.");
    const subject=human?.finalSubject ?? meta.subject;
    const body=human?.finalBody ?? draft.originalDraft;
    const unchanged=human?.action==="ACCEPT" && human.distance===0 &&
      normalized(meta.subject)===normalized(subject) && normalized(body,meta.signature)===normalized(draft.originalDraft,meta.signature);
    if(tx.select().from(deliveries).where(and(eq(deliveries.draftId,draft.id),eq(deliveries.mode,req.mode))).get() ||
      (live && tx.select().from(deliveries).where(and(eq(deliveries.category,category),eq(deliveries.mode,"LIVE"),
        eq(deliveries.state,"IN_FLIGHT"))).get())) conflict("Already attempted or category busy.");
    const id=randomUUID();
    tx.insert(deliveries).values({id,emailId:mail.id,draftId:draft.id,actor:req.actor,mode:req.mode,
      category,automatic:!!req.automatic,state:"IN_FLIGHT"}).run();
    return {category,revision:s.revision,credit:safe && unchanged,action:human?.action,distance:human?.distance,body,
      envelope:{id,to:mail.senderEmail,subject,body} satisfies Envelope};
  },{behavior:"immediate"});
  const {category,envelope}=claim;
  const own=and(eq(deliveries.id,envelope.id),eq(deliveries.state,"IN_FLIGHT"));
  let outcome:Result={status:"FAILED"};
  for(let attempt=1;attempt<=3;attempt++) {
    const current=state(db,category);
    if(current.stopped || current.revision!==claim.revision || (req.automatic && !active(current,c))) break;
    if(!db.update(deliveries).set({attempts:attempt}).where(own).run().changes) conflict("Claim expired.");
    try {
      outcome=await adapter.send(envelope,AbortSignal.timeout(8000));
    } catch {outcome={status:"UNKNOWN"};}
    if(outcome.status!=="RETRY") break;
    outcome={status:"FAILED"};
    if(attempt<3) await new Promise(resolve=>setTimeout(resolve,100*attempt));
  }
  return db.transaction(tx=>{
    const s=state(tx,category);
    const receipt=live && outcome.status==="DELIVERED" ? outcome.receipt : null;
    const confirmed=receipt && !tx.select().from(deliveries).where(eq(deliveries.receipt,receipt)).get();
    const status=confirmed?"DELIVERED":!live && outcome.status==="SIMULATED"?"SIMULATED":outcome.status==="FAILED"?"FAILED":"UNKNOWN";
    const record=tx.update(deliveries).set({state:status,receipt:confirmed?receipt:null,updatedAt:now(),
      detail:status==="UNKNOWN"?"Do not resend. Verify with provider.":null}).where(own).returning().get();
    if(!record) conflict("Verify delivery status.");
    if(!live) return record;
    if(status!=="DELIVERED") {
      reset(tx,category,"Delivery "+status,true);
      return record;
    }
    const action=req.automatic?"AUTO_SENT":claim.action==="ACCEPT"?"SENT_UNCHANGED":claim.action==="EDIT"?"EDITED":"REWRITTEN";
    const next=action==="EDITED"?"EDITED_AND_SENT":action==="REWRITTEN"?"REWRITTEN_AND_SENT":action;
    tx.update(drafts).set({sentAt:now(),humanAction:action,editDistanceRatio:claim.distance,finalSentText:claim.body}).where(eq(drafts.id,req.draftId)).run();
    tx.update(emails).set({status:next}).where(eq(emails.id,req.emailId)).run();
    tx.update(categoryAutonomy).set({totalSent:s.totalSent+1,totalEdited:s.totalEdited+Number(action==="EDITED"||action==="REWRITTEN"),updatedAt:now()})
      .where(eq(categoryAutonomy.category,category)).run();
    if(!req.automatic && claim.revision===s.revision) {
      if(claim.credit) {
        const n=s.consecutiveUnchangedCount+1;
        tx.update(categoryAutonomy).set({consecutiveUnchangedCount:n,lastRevokedReason:null})
          .where(eq(categoryAutonomy.category,category)).run();
        event(tx,category,n===threshold?"GRADUATED":"STREAK_INCREMENT",n===threshold?"Eligible, authorization required":"Confirmed unchanged "+envelope.id);
      } else reset(tx,category,"Changed or risk-gated delivery",true);
    }
    return record;
  },{behavior:"immediate"});
}

export function audit(db:InboxDb,emailId:string,actor:string,rating:"GOOD"|"FLAGGED_BAD",accuracy?:number,tone?:number) {
  return db.transaction(tx=>{
    const item=tx.select().from(deliveries).where(and(eq(deliveries.emailId,emailId),eq(deliveries.automatic,true),
      eq(deliveries.state,"DELIVERED"))).get();
    if(!item) conflict("No confirmed automatic delivery.");
    const bad=rating==="FLAGGED_BAD" || Math.min(accuracy??1,tone??1)<0.8;
    const updated=tx.update(drafts).set({auditStatus:bad?"FLAGGED_BAD":"GOOD"})
      .where(and(eq(drafts.id,item.draftId),eq(drafts.auditStatus,"UNAUDITED"))).run();
    if(!updated.changes) conflict("Already audited.");
    if(bad) reset(tx,item.category,"Quality drop: "+actor+" / "+emailId,true);
    return {flagged:bad};
  },{behavior:"immediate"});
}
