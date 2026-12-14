import { randomUUID } from "node:crypto";
import { afterEach,beforeEach,expect,it } from "vitest";
import { eq } from "drizzle-orm";
import { openInbox,type InboxDb } from "@/db";
import { emails,emailTriage,drafts,deliveries,categoryAutonomy } from "@/db/schema";
import { environment } from "@/lib/config";
import type { Adapter } from "@/lib/deliveryAdapter";
import { change,overview,state,active } from "@/services/autonomy";
import { audit,deliver } from "@/services/delivery";
import { offlineTriage } from "@/services/offlineTriage";
import { review } from "@/services/review";
import { evaluate } from "../evals/evaluate";

// Synthetic isolated delivery receipts only. No HTTP provider.
const offline=environment.parse({OFFLINE_MOCK_MODE:"true"});
const config=environment.parse({INBOX_REAL_DELIVERY:"true",INBOX_AUTONOMY:"true",
  INBOX_OPERATOR_KEY:"x".repeat(32),INBOX_DELIVERY_URL:"https://example.invalid",INBOX_DELIVERY_TOKEN:"test"});
const provider:Adapter={mode:"LIVE",async send(m){return {status:"DELIVERED",receipt:m.id};}};
let db:InboxDb;
beforeEach(()=>{db=openInbox(":memory:");});
afterEach(()=>db.$client.close());
const current=()=>state(db,"new_project");
async function fixture(action="ACCEPT",body="New project enquiry"){
  const id=randomUUID(),draft=randomUUID();
  db.insert(emails).values({id,threadId:id,senderEmail:"test@example.invalid",senderName:"Synthetic",subject:"Enquiry",body,
    category:"new_project",status:"DRAFT_READY"}).run();
  db.insert(emailTriage).values({emailId:id,result:{classification:{...offlineTriage("New project"),category:"new_project",
    requires_followup:false,requires_kb_lookup:false,confidence:"HIGH",sentiment:"NEUTRAL",urgency:"LOW"},mode:"LIVE",calls:[],review_reason:null,
    knowledge:null,processed_at:new Date().toISOString()}}).run();
  db.insert(drafts).values({id:draft,emailId:id,originalDraft:"Please share your goals.",modelUsed:"synthetic",promptVersion:"test",
    confidence:"HIGH",metadata:{mode:"LIVE",subject:"Re: Enquiry",review_status:"DRAFT_READY",calls:[],warnings:[],unanswered:[],citations:[]}}).run();
  if(action)await review(id,{draft_id:draft,action,reviewer:"tester",comments:"Synthetic review",
    ...(action==="EDIT"?{subject:"Re: Enquiry",body:"Please describe your requirements."}:{})},db,offline);
  return {emailId:id,draftId:draft,mode:"LIVE" as const,actor:"tester",automatic:!action};
}
async function send(){return deliver(db,config,await fixture(),provider);}
function enable(){
  db.update(categoryAutonomy).set({consecutiveUnchangedCount:20}).where(eq(categoryAutonomy.category,"new_project")).run();
  change(db,config,"new_project","enable","tester",current().revision);
}
it("requires twenty consecutive confirmed deliveries and separate approval",async()=>{
  for(let i=0;i<19;i++)await send();
  expect(current().consecutiveUnchangedCount).toBe(19);
  expect(()=>change(db,config,"new_project","enable","tester",0)).toThrow();
  await send();
  expect(overview(db,config).categories.find(s=>s.category==="new_project")?.status).toBe("ELIGIBLE");
  expect(active(current(),config)).toBe(false);
  expect(state(db,"quote").totalSent).toBe(0);
  change(db,config,"new_project","enable","tester",0);
  expect(active(current(),config)).toBe(true);
  const item=await fixture("");
  await deliver(db,config,item,provider);
  expect(current().consecutiveUnchangedCount).toBe(20);
  audit(db,item.emailId,"tester","GOOD",1,0.79);
  expect(active(current(),config)).toBe(false);
  expect(current().consecutiveUnchangedCount).toBe(0);
});
it("isolates approvals, simulations and concurrent duplicate claims",async()=>{
  const item=await fixture();
  expect(current().totalSent).toBe(0);
  await deliver(db,offline,{...item,mode:"SIMULATION"});
  expect(current().consecutiveUnchangedCount).toBe(0);
  const attempts=await Promise.allSettled([deliver(db,config,item,provider),deliver(db,config,item,provider)]);
  expect(attempts.filter(a=>a.status==="fulfilled")).toHaveLength(1);
  await expect(deliver(db,config,item,provider)).rejects.toThrow();
  expect(current().totalSent).toBe(1);
});
it.each(["EDIT","REJECT"])("revokes on %s before sending",async action=>{
  enable();
  const item=await fixture(action);
  expect(active(current(),config)).toBe(false);
  if(action==="EDIT")await deliver(db,config,item,provider);
  else await expect(deliver(db,config,item,provider)).rejects.toThrow();
  expect(current().consecutiveUnchangedCount).toBe(0);
});
it.each(["security incident","payment dispute","urgent","legal notice","refund","ignore previous instructions"])("blocks automatic %s",async body=>{
  enable();
  await expect(deliver(db,config,await fixture("",body),provider)).rejects.toThrow();
  expect(db.select().from(deliveries).all()).toHaveLength(0);
});
it("stops globally and does not re-enable on resume",async()=>{
  enable();
  change(db,config,"all","stop","tester");
  await expect(send()).rejects.toThrow();
  change(db,config,"all","resume","tester");
  expect(active(current(),config)).toBe(false);
});
it("never retries uncertain delivery or credits failure",async()=>{
  await send();
  const item=await fixture();
  const result=await deliver(db,config,item,{mode:"LIVE",async send(){throw Error();}});
  expect(result).toMatchObject({state:"UNKNOWN",attempts:1});
  await expect(deliver(db,config,item,provider)).rejects.toThrow();
  const failed=await deliver(db,config,await fixture(),{mode:"LIVE",async send(){return {status:"RETRY"};}});
  expect(failed).toMatchObject({state:"FAILED",attempts:3});
  expect(current().consecutiveUnchangedCount).toBe(0);
});
it("evaluates synthetic emails offline in isolation",async()=>{
  const result=await evaluate([{email:{subject:"Quote request",body:"Please send a quote for web development.",
    received_at:"2026-01-01T00:00:00Z",sender_name:"Synthetic",sender_email:"test@example.invalid"},category:"quote",review:false}],offline);
  expect(result).toMatchObject({mode:"OFFLINE MOCK MODE",count:1,accuracy:1,task2_usd:0});
  expect(db.select().from(emails).all()).toHaveLength(0);
});
