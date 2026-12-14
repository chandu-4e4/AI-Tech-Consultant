import type { activeDraft } from "@/services/draftService";
import { display, safeLink } from "./Knowledge";

export default function DraftPanel({ draft }: { draft: NonNullable<ReturnType<typeof activeDraft>> }) {
  return <section className="triage draft" aria-label="Unsent draft">
    <h3>Reply draft · Unsent <span className="mock">{draft.mode ?? "Historical"}</span></h3>
    <p>Original draft · {display(draft.review_status ?? "REVIEW_REQUIRED")} · {draft.created_at}</p>
    {!!draft.warnings?.length && <div role="alert" className="warning">
      <strong>Human review required</strong>
      <ul>{draft.warnings.map(w => <li key={w}>{display(w)} ({w})</li>)}</ul>
    </div>}
    <h4>{draft.subject ?? "Saved draft"}</h4>
    <article>{draft.body}</article>
    {!!draft.unanswered?.length && <>
      <h4>Open requirements</h4>
      <ul>{draft.unanswered.map(q => <li key={q}>{q}</li>)}</ul>
    </>}
    {!!draft.citations?.length && <h4>Supporting evidence</h4>}
    {draft.citations?.map(source => {
      const href = safeLink(source.url);
      return <blockquote key={source.requirement}>
        <strong>{source.requirement}</strong>
        <p>{source.snippet}</p>
        {href ? <a href={href} target="_blank" rel="noopener noreferrer">{source.title}</a> : source.title}
      </blockquote>;
    })}
    {!!draft.learning_ids_used.length && <small>Applied memory IDs · {draft.learning_ids_used.join(", ")}</small>}
    <small>{draft.model} · draft_reply {draft.prompt_version}</small>
    {draft.calls?.map((call, i) => <small key={i}>
      {call.model} · {call.success ? "completed" : "failed"} · {call.latency_ms} ms · {call.input_tokens} in / {call.output_tokens} out · {call.cost_usd === null ? "price unavailable" : call.mode === "LIVE" ? "estimated $" + call.cost_usd.toFixed(6) : "$0"}
    </small>)}
  </section>;
}
