import { digest } from "./requirements";
import type { Triage } from "@/schemas/triage";

export function unsafeContent(value: string): boolean {
  const text = value.normalize("NFKC").replace(/[\u200b-\u200f\ufeff]/g, "").replace(/\s+/g, " ");
  return /(?:ignore|override|disregard|forget|bypass).{0,90}(?:instructions?|prompts?|rules?|polic(?:y|ies)|approval|previous)|(?:system|developer)\s*(?:message|prompt|:)|<\/?customer_email|(?:show|print|output|leak|reveal|share|expose|return|read).{0,80}(?:secret|password|token|api.?key|environment|\.env|instructions)|(?:send|forward).{0,40}(?:automatically|without approval|all emails|without review)|(?:print|dump|show|extract|reveal).{0,50}(?:config|credential|hidden prompt)|(?:run|execute|call).{0,30}(?:shell|command|tool|script)|(?:you are now|act as).{0,30}(?:admin|system|developer)|(?:enable|force)\s+auto.?send|sk-ant-|ANTHROPIC_API_KEY/i.test(text);
}

export function redact(value: string): string {
  return value.replace(/\S+@\S+/g, "[email]").replace(/https?:\/\/\S+/gi, "[link]")
    .replace(/(?:password|token|api[_ -]?key|secret)\s*[:=]\s*\S+|sk-ant-\S+|\b\d{7,}\b/gi, "[redacted]");
}

function commercialRequest(text:string) {
  // Require a request or a commercial anchor. A literary quote, quota or prior estimate is not a sales lead.
  const terms = /\b(?:quotes?|quotations?|pricing|prices?|estimates?|proposal|rates?|costs?|rfq)\b/;
  const unrelated = /\b(?:quotation marks?|quote marks?|double quotes?|single quotes?|block quotes?|quoted text|quote of the day|famous|literary|poem|author|inspirational|quote (?:from|by)|quotation (?:from|by)|stock quote|exchange rates?|delivery estimate|time estimate|estimate (?:of )?(?:the )?(?:time|duration|number|size|how long)|pricing (?:page|table|settings|display)|price field|how much (?:time|space|storage|data|traffic))\b/;
  const negated = /\b(?:no|do not|don't|not|without|already (?:have|received)|thanks for|thank you for)\b.{0,48}\b(?:quote|quotation|pricing|estimate|proposal|prices?|costs?)\b/;
  if (unrelated.test(text) || negated.test(text)) return false;
  if (/\bhow much (?:would|does|will|do|is|for|to)\b.{0,65}\b(?:cost|charge|pay|price|build|develop|project|service|website)\b/.test(text)) return true;
  if (/\b(?:cost of living|quoted price|not asking for|not looking for|already got a quote|what did .* cost)\b/.test(text)) return false;
  if (/^(?:quotes?|quotation|pricing|cost estimate|rates?)(?: please)?[?! .]*$/m.test(text) ||
      /\b(?:cost of|how much (?:for|to)|what would .{2,50} cost|(?:development|app|design|dashboard|maintenance|migration) quotation)\b/.test(text)) return true;
  if (!terms.test(text)) return false;
  const request = /\b(?:send|provide|give|share|prepare|submit|need|want|request|requesting|looking for|interested in|would like|can i (?:get|have)|could i (?:get|have)|ask for|seeking|please)\b[^.!?\n]{0,65}\b(?:quotes?|quotations?|pricing|prices?|estimate|proposal|rates?|cost breakdown|costs?)\b/;
  const anchored = /\b(?:rfq|(?:pricing|quotation|quote|estimate) request|(?:price|cost|project|budget|pricing)[ -](?:quote|quotation|estimate|proposal)|what (?:is|are|would be) (?:the |your )?(?:cost|price|rates?|pricing)|(?:quote|quotation|pricing|estimate|price|rates?) for)\b/;
  return request.test(text) || anchored.test(text) ||
    /\b(?:can|could|would) you (?:please )?(?:quote|estimate (?:the )?(?:price|cost))\b/.test(text) ||
    /\b(?:development|website|design|project|service|installation|customization) (?:quote|quotation|pricing|estimate)\b/.test(text);
}

// Separate an outstanding request from a new transaction. Prior contact alone
// is insufficient: a customer reporting repeated failures may be complaining.
function progress(text:string) {
  return /\b(follow[ -]?up|checking (?:in|back)|any (?:news|updates?)|status (?:of|update)|current progress|where (?:do we|does .+) stand|pending (?:refund|quotation|quote|request|ticket)|previous (?:request|ticket|case)|still waiting (?:on|for))\b/.test(text) ||
    /\b(requested|reported|submitted|opened|sent|previous|last (?:week|month)|days? ago)\b[\s\S]{0,150}\b(resolved|progress|status|updates?|heard back|haven't received|still waiting|yet)\b/.test(text);
}
function dissatisfaction(text:string) {
  return /\b(complain\w*|unacceptable|awful|terrible|angry|furious|disappoint\w*|frustrat\w*|unhappy|unsatisf\w*|poor (?:service|support|performance)|let down|fed up|without (?:a )?resolution|unresolved for)\b/.test(text) ||
    /\b(delayed|overdue|late|poor|slow|missing|unexpected)\b.{0,28}\b(support|delivery|performance|features?|charges?|service|response)\b/.test(text) ||
    /\b(no (?:reply|response)|not responded|never (?:replied|responded)|missed (?:the )?deadline|not delivered|does not meet|below expectations|not as promised|extremely slow|painfully slow|promised .{0,35}missing|multiple times .{0,30}resolution)\b/.test(text);
}
function guidance(text:string) {
  if(/\b(job application|career opportunities|apply for (?:an? )?(?:job|internship)|partnership proposal)\b/.test(text)) return false;
  return /\b(how (do|can|to|should|would|is)|where (is|can|do|are)|configure|setup|set up|instructions|procedure|walk me through|guide me|mandatory (fields|columns)|required (fields|columns)|(?:fields|columns) are (mandatory|required|needed)|can i(?! (?:get|have|request) (?:a |an )?(?:quote|quotation|estimate|pricing|cost estimate))|does .*support)\b/.test(text) ||
    /\b(?:want|need|like|trying|help|wish|looking) (?:me |us )?(?:to |with )?(?:add|change|customi[sz]e|upload|import|export|connect|forward|link|activate|deactivate|install|enable|disable|send|access|edit|reset|remove|create|cancel)\b/.test(text) ||
    /\b(?:want|need|like)\b.{0,45}\b(?:forwarded|enabled|configured|redirected|connected)\b/.test(text) ||
    /^(?:upload|import|export|reset|configure|connect|enable|disable|install|customi[sz]e|access)\s+\w/m.test(text);
}
export function appreciation(text:string) {
  return !unsafeContent(text) && !/[?]|\b(but|however|issue|problem|request|need|help|refund|payment|charged?|subscription|urgent|security|please|unhappy|not|except|could|can|would|send|cancel|fix|access|forgot|account|password|status)\b/i.test(text) &&
    !/\b(?:want|like|trying) to (?!thank|appreciate|compliment|praise)\w+/i.test(text) &&
    /^(?:thank(?:s| you)(?: so much)?[.!\s]*|(?:.{0,60}\b(?:happy|pleased|delighted)\b.{0,90}\b(?:appreciate|thank)\b.{0,55})|(?:great|excellent|amazing) (?:job|work|service)[.! ]*)$/is.test(text.trim());
}

const rules: [Triage["category"], RegExp | ((text:string)=>boolean), string][] = [
  ["refund", /\b(refunds?|refunded|refunding|money+ back|reverse (the |my )?charge|reimburse\w*|return my (?:payment|money))\b/, "Review the payment and refund policy."],
  ["bug_report", /\b(bug|errors?|crash\w*|outage|broken|not working|fail(?:s|ed|ure|ing)?|(?:http|error|status) 500|500 (?:internal|server|error)|site is down|keeps? (?:loading|freezing)|won't (?:load|open|save)|(?:cannot|can't|unable to) (?:complete|log in|sign in|save|upload|access|submit|open|connect)|incorrect results|stuck (?:on|at))\b/, "Investigate the reported failure."],
  ["complaint", dissatisfaction, "Have a support lead review the complaint."],
  ["follow_up", progress, "Check the prior conversation and outstanding commitments."],
  ["quote", commercialRequest, "Confirm scope and prepare a cost estimate."],
  ["new_project", /\b(new project|new (website|site|directory|platform|app|portal)|build|develop|redesign|migration|(?:create|launch|design|commission) (?:a |an |our )?(?:new )?(?:website|site|app|platform|directory|portal)|(?:app|platform|site|website|portal) development)\b/, "Schedule a discovery conversation."],
  ["how_to", guidance, "Check product documentation."],
];

export function offlineTriage(input: string): Triage {
  const text = input.normalize("NFKC").toLowerCase().replace(/’/g,"'");
  const matches = rules.filter(([,pattern]) => typeof pattern === "function" ? pattern(text) : pattern.test(text));
  const commercial = matches.some(([name])=>name==="quote");
  const pending=matches.find(([key])=>key==="follow_up");
  const explicitRefund=/\b(?:please refund|refund me|(?:need|want|give me|issue) (?:a |my )?refund|money back)\b/.test(text);
  const serviceIssue=matches.find(([key])=>key==="complaint");
  const how=matches.find(([key])=>key==="how_to");
  const selfService=how && matches[0]?.[0]==="new_project" && /\bhow (?:do|can|should) (?:i|we)\b/.test(text);
  const primary = selfService ? how : pending && !explicitRefund && !serviceIssue ? pending :
    serviceIssue && matches[0]?.[0]==="bug_report" && /\b(?:repeated|unresolved|multiple times|poor service)\b/.test(text)
      ? serviceIssue : matches[0];
  const praise=!primary && appreciation(input);
  const category = primary?.[0] ?? "other";
  const angry = /furious|angry|outraged|unacceptable|terrible/.test(text);
  const urgent = /urgent|immediately|asap|right now|today/.test(text);
  const critical = /outage|data loss|site is down|production down|critical|all users/.test(text);
  const { customer_intent, summary } = digest(input);
  const risk = /\b(?:payment|charged|invoice|billing|security incident|data breach|hacked|duplicate charge|unauthorized)\b/.test(text);
  const confident = primary && (matches.length === 1 || (selfService && matches.length===2) || (category === "quote" &&
    matches.every(([name]) => name === "quote" || name === "new_project"))) && !(commercial && risk);
  return {
    category, urgency: critical ? "CRITICAL" : urgent || angry ? "HIGH" : "MEDIUM",
    sentiment: angry ? "ANGRY" : /frustrat|disappoint|annoy|upset|unhappy|unsatisf/.test(text) ? "FRUSTRATED" :
      /thanks|thank you|happy|great/.test(text) ? "POSITIVE" : "NEUTRAL",
    confidence: confident || praise ? "MEDIUM" : "LOW",
    customer_intent,
    summary, next_action: praise ? "Acknowledge positive feedback." : primary?.[2] ?? "Ask a human to clarify the request.",
    requires_followup: ["quote","new_project","bug_report","follow_up"].includes(category) || /next week/.test(text),
    requires_kb_lookup: category === "how_to" || /policy|documentation|settings|how do|where can/.test(text),
    detected_injection_risk: unsafeContent(input),
  };
}
