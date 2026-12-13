import type { TriageResult } from "@/schemas/triage";

import Knowledge, { display } from "./Knowledge";
import { digest, knowledgeRequests, riskReasons, supported } from "@/services/requirements";
import { redact } from "@/services/offlineTriage";

const reasons: Record<string, string> = {
  FINANCIAL_RISK: "Payment risk requires human review.",
  DUPLICATE_CHARGE: "Possible duplicate charge.",
  REFUND_AUTHORIZATION: "Refund requires human authorization.",
  MULTIPLE_INTENTS: "Several customer intents need separate review.",
  KB_UNAVAILABLE: "Knowledge Brain is offline or timed out.",
  KB_GAP: "No sufficiently supported answer was found.",
  KB_MODE_MISMATCH: "Task 1 and the inbox must run in the same mode.",
  KB_INVALID_RESPONSE: "The knowledge response could not be verified.",
  MISSING_CREDENTIALS: "Claude credentials are missing. No classification was performed.",
  INJECTION_RISK: "Possible instruction override or credential request detected.",
  LOW_CONFIDENCE: "Classification confidence is low.",
  URGENT_REVIEW: "This issue needs prompt human attention.",
  SCHEMA_VALIDATION_FAILED: "Claude did not return a valid classification or tool call.",
};

export default function TriagePanel({ result, raw }: { result: TriageResult; raw: string }) {
  const { classification: c, knowledge: kb, review_reason: reason } = result;
  // Present legacy records without writing back or repeating a model call.
  const legacy = !result.review_reasons;
  const brief = legacy && c && result.mode === "OFFLINE MOCK MODE" ? digest(redact(raw)) : c;
  const factors = result.review_reasons ?? (reason ? [reason, ...(c ? riskReasons(raw, c) : [])] : []);
  const gaps = result.coverage?.filter(item => !item.evidence).map(item => item.requirement)
    ?? (legacy && kb ? knowledgeRequests(redact(raw)).filter(part => !supported(part, kb)) : []);
  return <div className="triage">
    <h3>Classification <span className="mock">{result.mode}</span></h3>
    {!!factors.length && <div role="alert" className="warning"><strong>Human review required</strong>
      <ul>{[...new Set(factors)].map(code => <li key={code}>{reasons[code] ?? display(code)}</li>)}</ul>
    </div>}
    {!!gaps.length && <div className="warning"><strong>Unanswered requirements · human review needed</strong>
      <ul>{gaps.map(part => <li key={part}>{part}</li>)}</ul>
      {legacy && <small>Historical result. Saved status unchanged.</small>}
    </div>}
    {c && <>
      <dl>
        <div><dt>Category</dt><dd>{display(c.category)}</dd></div>
        <div><dt>Urgency</dt><dd>{display(c.urgency)}</dd></div>
        <div><dt>Sentiment</dt><dd>{display(c.sentiment)}</dd></div>
        <div><dt>Confidence</dt><dd>{display(c.confidence)}</dd></div>
      </dl>
      <p><strong>Intent</strong> {brief?.customer_intent}</p>
      <p><strong>Summary</strong> {brief?.summary}</p>
      <p><strong>Next action</strong> {c.next_action}</p>
      <p>Follow-up {c.requires_followup ? "needed" : "not requested"} · Knowledge lookup {c.requires_kb_lookup ? "needed" : "not requested"}</p>
    </>}
    {result.coverage ? result.coverage.map(item => item.evidence && <section key={item.requirement}>
      <h3>{item.requirement}</h3>
      <Knowledge evidence={item.evidence}/>
    </section>) : kb && <Knowledge evidence={kb}/>}
    {result.calls.map((call, i) => <small key={i}>
      {call.prompt_id} {call.version} · {call.model} · {call.success ? "completed" : "failed"} · {call.latency_ms} ms · {call.input_tokens} in / {call.output_tokens} out · {call.cost_usd === null ? "price unavailable" :
        call.mode === "LIVE" ? "estimated $" + call.cost_usd.toFixed(6) + " / ₹" + call.cost_inr?.toFixed(5) : "$0 / ₹0"}
    </small>)}
  </div>;
}
