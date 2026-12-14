import { BrainClient } from "@/lib/kbClient";
import { Review } from "@/lib/claudeRouter";
import type { Settings } from "@/lib/config";
import type { DraftMeta } from "@/schemas/draft";
import { askData, type Evidence, type TriageResult } from "@/schemas/triage";
import { unsafeContent, redact } from "./offlineTriage";
import { supported } from "./requirements";

const restricted = /[<>$€£₹@]|https?:|www\.|\b(?:payments?|charg(?:es?|ed)|refunds?|discounts?|prices?|pricing|billing|fees?|costs?|free|credit|coupon|usd|inr|eur|waive|guarantee|policy|promise|password|credentials?|secret|token|api key|delete|erase|transfer|execute|script|wire|send|contact|call|ignore|instructions|approved|authorized|will|always|never)\b/i;

// Match the operation as well as the topic. A delivery address in a
// discussion of replies does not explain how to create an account.
function answersAction(request:string, text:string) {
  if(/\b(?:forward(?:ed|ing)?|add|create|enable)\b/i.test(request) &&
     /\b(?:remove[ds]?|disable[ds]?|cancel(?:led)?)\b/i.test(text) &&
     !/\b(?:functionality|support|feature|option|service)\b.{0,45}\b(?:has been removed|discontinued|no longer supported)\b/i.test(text)) return false;
  if(/\b(?:upload|import)\b/i.test(request) && !/\b(?:navigate|open|select|choose|click|go to|press|enter|drag|steps?)\b/i.test(text)) return false;
  const actions:[RegExp,RegExp][]=[
    [/\b(?:create|add|set up)\b/i,/\b(?:creat(?:e|es|ing)|add(?:ing)?|set up|new|paste|insert)\b/i],
    [/\b(?:forward(?:ed|ing)?)\b/i,/\bforward(?:ing|ed|ers?)?\b/i],
    [/\b(?:upload|import)\b/i,/\b(?:upload|import)\w*\b/i],
    [/\b(?:change|edit|customi[sz]e)\b/i,/\b(?:change\w*|edit\w*|custom|modify|update|adjust)\b/i],
    [/\b(?:send|deliver)\b/i,/\b(?:send|deliver|mailing|emailing)\w*\b/i],
    [/\baccess\b/i,/\b(?:open|access|sign in|log in)\b/i],
    [/\bcancel\b/i,/\b(?:cancel|end)\w*\b/i],
  ];
  return actions.every(([ask,answer])=>!ask.test(request)||answer.test(text));
}

function safeLine(text:string){
  return /^[\p{L}\d][^!?]{10,700}\.$/u.test(text) && !text.endsWith("..") &&
    !restricted.test(text) && redact(text)===text && !/[\x60*[\]{}\\]/.test(text);
}

// Only whole sentences, never model summaries, raw Markdown or arbitrary article fragments.
export function passage(requirement: string, evidence: Evidence, source: Evidence["citations"][number], content: string) {
  if (unsafeContent(content)) return;
  const supportedText=(snippet:string)=>safeLine(snippet) && answersAction(requirement,snippet) &&
    supported(requirement,{...evidence,citations:[{...source,snippet}]});
  // Preserve every step in a contiguous Markdown procedure and its prerequisites.
  // A navigation separator between labels is display text, not an HTML tag.
  const lines=content.split(/\r?\n/);
  const lists:string[][]=[];
  let current:string[]=[];
  for(const raw of lines){
    if(!raw.trim()) continue;
    if(!/^\s*[-•]\s+/.test(raw)){ current=[]; continue; }
    if(!current.length) lists.push(current);
    current.push(raw.trim().slice(2).trim().replace(/(?<=\w) >{1,2} (?=\w)/g," › "));
  }
  const procedures=lists.filter(group=>group.length>=2 && group.some(s=>/^(?:go to|navigate|open|click|select|choose|enter|press|save|upload)\b/i.test(s)));
  if(procedures.length===1 && !/\b(?:step \d|permanently|critical warning)\b/i.test(content)){
    const group=procedures[0]!;
    const prior=lists.slice(0,lists.indexOf(group));
    const block=[...prior.flat(),...group];
    const snippet=block.join(" ");
    if(block.every(s=>s.endsWith(".")) && supportedText(snippet)) return {...source,snippet,requirement};
  }
  if(procedures.length || /\b(?:critical warning|permanently remove)\b/i.test(content)) return;
  const sentences = content.split(/(?<=[.!?])\s+|\r?\n/);
  const procedural = /\b(how|steps?|procedure|instructions?|process)\b/i.test(requirement);
  const steps = procedural ? sentences.filter(s =>
    /\b(then|next|finally|open|click|select|choose|press|save|enter|upload|step)\b/i.test(s)) : [];
  if (steps.length > 1) {
    // Keep adjacent instructions together or decline to excerpt a partial sequence.
    const start = sentences.indexOf(steps[0]!);
    const block = sentences.slice(start, sentences.lastIndexOf(steps[steps.length - 1]!) + 1);
    if (block.some(s => !s.trim().endsWith("."))) return;
    sentences.splice(0, sentences.length, block.join(" "));
  }
  for (const line of sentences) {
    const snippet = line.trim();
    if (supportedText(snippet)) {
      return { ...source, snippet, requirement };
    }
  }
}

export async function verifyEvidence(parts: string[], triage: TriageResult, config: Settings, warnings: Set<string>) {
  const citations: DraftMeta["citations"] = [];
  const unanswered: string[] = [];
  const client = new BrainClient(config.TASK1_BASE_URL, config.OFFLINE_MOCK_MODE);
  for (const [index, requirement] of parts.entries()) {
    const evidence = triage.coverage?.find(item => item.requirement === requirement)?.evidence;
    const parsed = askData.safeParse(evidence);
    if (index < 2 && evidence && parsed.success && evidence.answered &&
        ["HIGH","MEDIUM"].includes(evidence.confidence) && evidence.citations.length &&
        (evidence.model_used === "OFFLINE MOCK MODE") === config.OFFLINE_MOCK_MODE &&
        !unsafeContent(evidence.question) && !warnings.has("KB_OFFLINE")) {
      try {
        // Revalidate the stored tool result against Task 1, including removal and changed chunks.
        const search = await client.search(evidence.question);
        if (search.query !== evidence.question) throw new Review("KB_INVALID_RESPONSE");
        for (const source of evidence.citations) {
          const hit = search.hits.find(h => h.chunk_id === source.chunk_id && h.article_id === source.article_id &&
            h.url === source.url && h.title===source.title && h.content.startsWith(source.snippet));
          if (!hit) continue;
          const found = passage(requirement, evidence, source, hit.content);
          if (found) { citations.push(found); break; }
        }
      } catch (error) {
        warnings.add(error instanceof Review && error.message !== "KB_UNAVAILABLE" ? error.message : "KB_OFFLINE");
      }
    }
    if (!citations.some(c => c.requirement === requirement)) unanswered.push(requirement);
  }
  if (unanswered.length) warnings.add("KB_GAP");
  return { citations, unanswered };
}
