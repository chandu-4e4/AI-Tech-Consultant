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

const rules: [Triage["category"], RegExp, string][] = [
  ["refund", /\b(refunds?|money back|reverse (the |my )?charge|reimburse\w*)\b/, "Review the payment and refund policy."],
  ["bug_report", /\b(bug|error|crash\w*|outage|broken|not working|fails?|500|site is down)\b/, "Investigate the reported failure."],
  ["complaint", /\b(complain\w*|unacceptable|awful|terrible|angry|furious|disappointed|frustrated|poor service)\b/, "Have a support lead review the complaint."],
  ["follow_up", /\b(follow[ -]?up|checking in|any updates?|status of|checking back)\b/, "Check the prior conversation and outstanding commitments."],
  ["quote", /\b(quot[ea]s?|estimate|proposal|how much|pricing|cost to)\b/, "Confirm scope and prepare a cost estimate."],
  ["new_project", /\b(new project|new (website|site|directory|platform)|build|develop|redesign|migration)\b/, "Schedule a discovery conversation."],
  ["how_to", /\b(how (do|can|to|should)|where (is|can|do)|configure|setup|set up|instructions|procedure|mandatory (fields|columns)|required (fields|columns)|fields are (mandatory|required)|can i|does .*support)\b/, "Check product documentation."],
];

export function offlineTriage(input: string): Triage {
  const text = input.toLowerCase();
  const matches = rules.filter(([, pattern]) => pattern.test(text));
  const primary = matches[0];
  const category = primary?.[0] ?? "other";
  const angry = /furious|angry|outraged|unacceptable|terrible/.test(text);
  const urgent = /urgent|immediately|asap|right now|today/.test(text);
  const critical = /outage|data loss|site is down|production down|critical|all users/.test(text);
  const { customer_intent, summary } = digest(input);
  const confident = primary && matches.length === 1;
  return {
    category, urgency: critical ? "CRITICAL" : urgent || angry ? "HIGH" : "MEDIUM",
    sentiment: angry ? "ANGRY" : /frustrat|disappoint|annoy|upset/.test(text) ? "FRUSTRATED" :
      /thanks|thank you|happy|great/.test(text) ? "POSITIVE" : "NEUTRAL",
    confidence: confident ? "MEDIUM" : "LOW",
    customer_intent,
    summary, next_action: primary?.[2] ?? "Ask a human to clarify the request.",
    requires_followup: ["quote","new_project","bug_report","follow_up"].includes(category) || /next week/.test(text),
    requires_kb_lookup: category === "how_to" || /policy|documentation|settings|how do|where can/.test(text),
    detected_injection_risk: unsafeContent(input),
  };
}
