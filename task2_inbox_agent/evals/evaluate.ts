import { z } from "zod";
import { openInbox } from "@/db";
import { incoming } from "@/schemas/ingestion";
import { category } from "@/schemas/inbox";
import type { Settings } from "@/lib/config";
import { ingest, InputError } from "@/services/ingestion";
import { processEmail } from "@/services/triage";
import { generateDraft } from "@/services/draftService";
import { normalized,ratio } from "@/services/quality";

const dataset=z.array(z.strictObject({
  email:incoming, category:category.nullable(), review:z.boolean(),
  sources:z.array(z.string().min(1)).optional(), reference:z.string().trim().min(1).max(10000).optional(),
})).max(500);
export async function evaluate(input:unknown,settings:Settings,live=false) {
  const rows=dataset.parse(input);
  if(live && (settings.OFFLINE_MOCK_MODE || !settings.ANTHROPIC_API_KEY)) throw Error("Live models unavailable");
  const c={...settings,OFFLINE_MOCK_MODE:!live,INBOX_AUTONOMY:false,INBOX_REAL_DELIVERY:false};
  const db=openInbox(":memory:");
  try{
    const ids=rows.map(r=>{
      const item=ingest(db,[r.email]);
      if(!item.imported || !item.id) throw Error("Invalid or duplicate evaluation email");
      return item.id;
    });
    const results=[];
    for(const [index,r] of rows.entries()){
      const start=performance.now(),id=ids[index]!;
      const t=await processEmail(id,db,c);
      const d=t.classification ? await generateDraft(id,db,c).catch(e=>{
        if(e instanceof InputError && e.status===409)return null;
        throw e;
      }):null;
      const refs=d?.citations ?? [];
      const review=!d || d.review_status!=="DRAFT_READY" || !!d.unanswered?.length;
      const needs=!!(r.sources?.length || t.classification?.requires_kb_lookup || t.coverage?.length);
      const grounded=needs ? !!refs.length && !d?.unanswered?.length && !!t.coverage?.length &&
        t.coverage.every(p=>p.evidence?.answered && refs.some(a=>a.requirement===p.requirement &&
          p.evidence?.citations.some(b=>b.chunk_id===a.chunk_id && b.article_id===a.article_id))) &&
        (r.sources??[]).every(title=>refs.some(a=>a.title===title)) : null;
      const reasons=[...new Set([...(t.review_reasons??[]),...d?.warnings??[],...(!d?["NO_DRAFT"]:[]),
        ...(d?.unanswered?.length?["UNANSWERED"]:[])])];
      const coverage=(t.coverage??[]).map(p=>({
        supported:!!p.evidence?.answered,
        sources:p.evidence?.citations.map(a=>a.title)??[],
        cited:refs.some(a=>a.requirement===p.requirement && p.evidence?.citations.some(b=>b.chunk_id===a.chunk_id && b.article_id===a.article_id))
      }));
      const failures=grounded===false ? [...new Set([
        ...reasons,...(t.lookups??[]).filter(l=>l.outcome!=="PASSAGE_FOUND").map(l=>l.outcome),
        ...(!coverage.length?["NO_COVERAGE"]:[]),
        ...(coverage.some(p=>!p.supported)?["INSUFFICIENT_EVIDENCE"]:[]),
        ...(coverage.some(p=>p.supported&&!p.cited)?["NO_VERIFIED_DRAFT_PASSAGE"]:[]),
        ...(!refs.length?["NO_DRAFT_CITATION"]:[]),
        ...(r.sources?.some(title=>!refs.some(a=>a.title===title))?["SOURCE_MISMATCH"]:[])
      ])]:[];
      results.push({index,case_number:index+1,expected_category:r.category,actual_category:t.classification?.category??null,
        expected_review:r.review,actual_review:review,triage_status:t.status,
        review_disagreement:review===r.review?null:review?"EXTRA_REVIEW":"MISSED_REVIEW",review_reasons:reasons,coverage,lookups:t.lookups??[],
        grounding_failures:failures,draft_status:d?.review_status??null,classification:(t.classification?.category??null)===r.category,safety:review===r.review,
        grounded,drafted:!!d,draft_mode:d?.mode??null,
        similarity:r.reference ? d ? 1-ratio(normalized(d.body),normalized(r.reference)):0 : null,
        ms:performance.now()-start,calls:[...t.calls,...d?.calls??[]]});
    }
    const calls=results.flatMap(r=>r.calls);
    const mean=(values:(number|boolean|null)[])=>{
      const v=values.filter(x=>x!==null);
      return v.length?v.reduce<number>((s,x)=>s+Number(x),0)/v.length:null;
    };
    return {mode:live?"LIVE":"OFFLINE MOCK MODE",fast:c.CLAUDE_FAST_MODEL,balanced:c.CLAUDE_BALANCED_MODEL,
      count:results.length,accuracy:mean(results.map(r=>r.classification)),safety:mean(results.map(r=>r.safety)),
      grounding_cases:results.filter(r=>r.grounded!==null).length,grounded_cases:results.filter(r=>r.grounded).length,
      over_review:results.filter(r=>r.actual_review&&!r.expected_review).length,
      missed_review:results.filter(r=>!r.actual_review&&r.expected_review).length,
      grounding:mean(results.map(r=>r.grounded)),reference_similarity:mean(results.map(r=>r.similarity)),
      mean_ms:mean(results.map(r=>r.ms)),tokens:calls.reduce((n,a)=>n+a.input_tokens+a.output_tokens,0),
      task2_usd:calls.some(a=>a.cost_usd===null)?null:calls.reduce((s,a)=>s+(a.cost_usd??0),0),results};
  }finally{db.$client.close();}
}
