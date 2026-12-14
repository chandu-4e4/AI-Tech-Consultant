import type { Evidence, Triage } from "@/schemas/triage";

function shorten(text: string, max: number) {
  if (text.length <= max) return text;
  return text.slice(0, max - 1).replace(/\s+\S*$/, "") + "…";
}

export function requests(input: string) {
  const [subject, ...lines] = input.split(/\r?\n/);
  const body = lines.join("\n").trim() || subject || "";
  const parts = body.replace(/[ \t]+/g, " ").replace(/^(?:hi|hello|dear|hey)\b[^,\n!?]{0,32}[!,\n]\s*/i, "")
    .split(/(?:[.?!;]+\s+|\n+|,?\s+(?:and|also|plus|as well as|along with|including)\s+(?=(?:(?:please|also|the)\s+)*(?:how|what|which|where|when|why|can|could|do|is|are|whether|confirm|explain|list|provide|show|tell|let me know|send|refund|reverse|mandatory|required|necessary|minimum|steps|fields|columns|pricing|limits|requirements|instructions|i need|we need|i want|we want|import|export|configure|reset|install|remove|create|update|enable|disable|delete|change)\b))/i)
    .map(s => s.replace(/^[\s*•-]+|[.?!,\s]+$/g, "")
      .replace(/^(?:also\s+)?(?:please\s+)?(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:tell me |explain |show me |let me know )?/i, "")
      .replace(/\s+/g, " ").trim())
    .filter(s => s && !/^(?:thanks|thank you|regards|best regards|sincerely|hello|hi)\b/i.test(s));
  const focused = parts.filter(s => /\b(?:how|what|which|where|when|why|can|could|need|want|would like|help|steps|requirements?|fields?|columns?|mandatory|required|refund|charge[ds]?|payment|issue|error|quote|estimate|pricing|send|request|confirm|provide|list|update|import|export|configure|install|enable|disable|build|create|limit|deadline|before|by|urgent|asap|twice|paid|billed|duplicate|reset|install|remove|delete|change|without|must|only|cannot|unable)\b/i.test(s));
  const selected = focused.length ? focused : parts.length ? parts : [body.trim() || "Unclear request"];
  // Keep a subject-only question when the body supplies a distinct follow-up.
  if (lines.length && subject && /^(?:how |what |which |where )/i.test(subject) &&
      !body.toLowerCase().includes(subject.toLowerCase().replace(/\?$/, ""))) selected.unshift(subject);
  return [...new Set(selected)];
}

export function knowledgeRequests(input: string) {
  const parts = requests(input);
  // Background statements provide context, but do not consume a tool round.
  const questions = parts.filter(p => !/^(?:i am|i'm|we are|we're|i have|we have|our team is)\b/i.test(p) ||
    /\b(how|what|which|where|must|need|require|cannot|unable|please|mandatory)\b/i.test(p));
  const distinct:string[]=[];
  for(const part of questions.length ? questions : parts) {
    const previous=distinct.at(-1);
    if(previous && /^how (?:to|can (?:i|we)|do (?:i|we)) (?:do|achieve|accomplish) (?:that|this|it)$/i.test(part)) continue;
    const repeated = part.match(/^how (?:to|can (?:i|we)|do (?:i|we)) (\w+) (?:them|it|that|this)$/i);
    if (previous && repeated && new RegExp(`\\b${repeated[1]}\\b`, "i").test(previous)) continue;
    // A restated action with the same object is one request. Never collapse
    // qualifiers such as limits, negation, or a separate fields question.
    const action=(s:string)=>s.toLowerCase().replace(/^(?:(?:i|we) (?:need|want|would like) to|how (?:can|do) (?:i|we)|how to)\s+/,"");
    if(previous && action(previous)===action(part)){
      if(/^how /i.test(part)) distinct[distinct.length-1]=part;
    }else distinct.push(part);
  }
  return distinct;
}

export function knowledgeQuery(requirement: string, subject: string, earlier?: string) {
  const topic = (s: string) => s.trim().replace(/[.?!]+$/, "");
  const contextual = /\b(?:it|them|that|this|these|those)\b/i.test(requirement);
  const technology = requirement.match(/\b(?:using|with|via)\s+([A-Z][A-Z0-9]{1,8})\b/);
  // A named technique is useful query context. Preserve the original request
  // for evidence validation, even when searching for its configuration page.
  if (technology && /\b(?:change|edit|customi[sz]e|style|design)\b/i.test(requirement) &&
      !/\b(?:fields?|columns?|limit|mandatory|required|not|without|only)\b/i.test(requirement)) {
    return `configure custom ${technology[1]} for ${topic(requirement)}`;
  }
  const request = topic(requirement);
  if (contextual || /\b(?:fields?|columns?|headers?|limits?)\b/i.test(request) || earlier) {
    return [request, topic(subject), earlier?.slice(0, 130)].filter(Boolean).join(" ");
  }
  // Keep subject context separate from the object of the requested action.
  return [request, topic(subject)].filter(Boolean).join(". ");
}

export function digest(input: string) {
  const parts = requests(input);
  const actions = parts.map(p => p.replace(/^(?:how (?:do|can|should) (?:i|we)|how to|(?:i|we) (?:want|need|would like) to|(?:can|could) (?:i|we))\s+/i, ""));
  const goal = actions.slice(0, 3).map(p => {
    const phrase = p.replace(/^(?:which|what) (.+?) (?:are|is) (mandatory|required|needed)$/i, "identify $2 $1")
      .replace(/^(?:what|which|where|when|why)\b/i, word => "clarify " + word.toLowerCase())
      .replace(/^(?:i|we) (?:was |were )?(charged|billed|paid) (twice|two times)\b.*/i, "resolve a possible duplicate payment")
      .replace(/^(?:i|we) (?:need|want|would like) (?:a |an )?/i, "obtain ");
    if (phrase === p && /\b(crash\w*|fails?|error|not working|broken)\b/i.test(p)) {
      return "investigate " + shorten(p, 65);
    }
    return shorten(phrase, 80);
  }).join(" · ");
  return {
    customer_intent: "Request — " + goal + (parts.length > 3 ? " …" : ""),
    summary: shorten(parts.slice(0, 4).map(p => shorten(p, 110)).join(". "), 280) + (parts.length > 4 ? " …" : ""),
  };
}

export function riskReasons(raw: string, c: Triage) {
  const duplicate = /\b(?:duplicate|double|twice|two|multiple)\b.{0,45}\b(?:bill\w*|charg\w*|payment\w*|debit\w*|transactions?)\b|\b(?:charged|billed|debited|deducted|paid|payment|charge)\b.{0,35}\b(?:twice|double|duplicate|two times)\b/is.test(raw);
  const refund = c.category === "refund" || /\b(refund(?:s|ed|ing)?|money+ back|reimburse\w*|reverse (?:the |my )?charge)\b/i.test(raw);
  const complaint = c.category === "complaint" || /\b(complain\w*|unacceptable|angry|furious|frustrated|terrible)\b/i.test(raw);
  const factors = [];
  if (duplicate || refund || /\b(payment[s]?|billing|charges?|charged|credit card|debit|invoice|transaction[s]?)\b/i.test(raw)) factors.push("FINANCIAL_RISK");
  if (duplicate) factors.push("DUPLICATE_CHARGE");
  if (refund) factors.push("REFUND_AUTHORIZATION");
  if (c.urgency === "CRITICAL" || (c.urgency === "HIGH" && (complaint || duplicate))) factors.push("URGENT_REVIEW");
  if ((refund && (duplicate || complaint)) || (complaint && c.requires_kb_lookup)) factors.push("MULTIPLE_INTENTS");
  if (c.confidence === "LOW") factors.push("LOW_CONFIDENCE");
  return factors;
}

const fields = /\b(fields?|columns?|headers?|attributes?)\b/i;
const required = /\b(required|mandatory|must|necessary|compulsory|minimum|needed)\b/i;
export const isRequiredFieldRequest = (text: string) => fields.test(text) && required.test(text);
const procedure = /\b(how|steps?|procedure|instructions?|process)\b/i;
export function supported(part: string, evidence: Evidence, single = false) {
  // Evaluate source text only. A title or a repeated question is not evidence.
  const text = evidence.citations.map(s => s.snippet.replace(/https?:\/\/\S+/gi, "").replace(/[*#\x60]/g, "")).join("\n");
  if (isRequiredFieldRequest(part)) {
    return text.replace(/(?:fields?|columns?|attributes?|headers?)\s*\n\s*[-•]\s*/gi, m => m.trim().slice(0, -1).trim() + ": ")
      .replace(/:\s*\n\s*[-+•]?\s*/g, ": ").split(/\n|[.!?]\s+/).some(line => {
      if (!fields.test(line) || !required.test(line) ||
          /\?|not required|optional|see |below|above|documentation|refer to|depend|guide|following|specified|listed|described|vary|overview/i.test(line)) return false;
      const list = line.match(/(?:fields?|columns?|headers?|attributes?)\s*(?:include|are|must include|:)\s*(.+)$/i)?.[1];
      if (list && !/^(?:mandatory|required|needed|necessary|important|compulsory)\b/i.test(list)) {
        return /^[\w -]{2,60}(?:,|\s+and\s+|$)/i.test(list);
      }
      return /\b[\w-]+(?:,\s*|\s+and\s+)[\w-]+\s+are (?:required|mandatory)/i.test(line);
    });
  }
  const words = part.toLowerCase().match(/[a-z0-9]{3,}/g)?.filter(w =>
    !/^(what|which|where|how|can|the|and|for|are|you|our|please|need|steps|that|with|from|this|does|have|would|could|procedure|instructions)$/.test(w)) ?? [];
  const relevant = words.some(w => text.toLowerCase().includes(w.replace(/s$/, "")));
  if (/\b(limit|maximum|minimum|size|how many|how much|pricing|cost)\b/i.test(part)) {
    return relevant && /\d|\bunlimited\b/i.test(text);
  }
  if (procedure.test(part)) {
    // A single live /ask has its own grounded answer. Offline previews need explicit steps.
    if (single && evidence.model_used !== "OFFLINE MOCK MODE") return true;
    return relevant && /\b(open|click|choose|select|navigate|go to|enter|press|save|drag|upload|follow these steps|step 1)\b|(?:^|\n)\s*1[.)] /i.test(text);
  }
  // Generic follow-ups need more than a repeated keyword or article heading.
  const detail = /\b(?:can|cannot|must|supports?|available|requires?|use|under|from|via|provided|allows?|includes?|enabled|disabled|within|select|open|click|go to)\b/i;
  return relevant && detail.test(text) && text.length > 15 && !text.trim().endsWith("?");
}
