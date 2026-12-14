"use client";

import ExtractionStatus from "./ExtractionStatus";
import type { ExtractionInfo } from "@/services/review";
import { useState } from "react";
import { diffWordsWithSpace } from "diff";
import type { Feedback } from "@/services/learning";
import type { activeDraft } from "@/services/draftService";

function Changes({ original, final }: { original:string; final:string }) {
  const changes = diffWordsWithSpace(original, final, { maxEditLength: 500 });
  return <details><summary>Compare wording</summary>
    <div className="comparison">{changes ? changes.map((part,i) => part.added ? <ins key={i}>{part.value}</ins>
      : part.removed ? <del key={i}>{part.value}</del> : part.value) : "Large rewrite. See the original and approved response separately."}</div>
  </details>;
}

const labels = { ACCEPT:"Accept unchanged", EDIT:"Edit draft", REWRITE:"Write independently", REJECT:"Reject draft" };
export default function ReviewPanel({ draft, saved, offline, extraction=null }: {
  extraction?:ExtractionInfo;
  draft:NonNullable<ReturnType<typeof activeDraft>>; saved:Feedback|null; offline:boolean;
}) {
  const [action,setAction] = useState<keyof typeof labels>("ACCEPT");
  const [edits,setEdits] = useState({ subject:draft.subject ?? "", body:draft.body });
  const [rewrite,setRewrite] = useState({ subject:draft.subject ?? "", body:"" });
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const [submitted,setSubmitted] = useState<{feedback:Feedback;extraction:ExtractionInfo}|null>(null);
  const review = saved ?? submitted?.feedback;
  const independent = action === "REWRITE";
  const editing = independent || action === "EDIT";
  const text = independent ? rewrite : edits;
  const setText = independent ? setRewrite : setEdits;
  if (review) return <section className="triage draft">
    <h3>{review.action === "REJECT" ? "Rejected" : "Approved"} · Unsent</h3>
    <p>{labels[review.action]} · {review.reviewer} · {review.createdAt}</p>
    {review.comments && <p>Feedback · {review.comments}</p>}
    {review.finalBody && <>
      <h4>{review.finalSubject}</h4><article>{review.finalBody}</article>
      <Changes original={review.originalSubject+"\n"+review.originalBody} final={review.finalSubject+"\n"+review.finalBody}/>
      <small>Normalized distance {review.distance?.toFixed(3)}</small>
    </>}
    <ExtractionStatus info={saved ? extraction : submitted?.extraction ?? null} offline={offline}/>
    <a href="/learnings">Review learning candidates and quality →</a>
  </section>;
  if (!draft.subject) return <p>Historical draft · Read only</p>;
  return <section className="triage">
    <h3>Human review</h3>
    <p>One final decision per draft. Nothing will be sent.</p>
    {!!draft.warnings?.length && <p className="warning">Review the flagged risks and open requirements above before approving a response.</p>}
    <form className="review-form" onSubmit={async event => {
      event.preventDefault();
      if (busy || !window.confirm("Record this decision permanently? No email will be sent.")) return;
      const fields = Object.fromEntries(new FormData(event.currentTarget));
      setBusy(true); setError("");
      try {
        const response = await fetch("/api/v1/emails/"+draft.email_id+"/review", {method:"POST",
          headers:{"Content-Type":"application/json"},body:JSON.stringify({...fields,action,draft_id:draft.id})});
        const result = await response.json();
        if (!response.ok) { setError(result.message); return; }
        setSubmitted(result.data);
      } catch { setError("Check saved feedback before retrying."); }
      finally { setBusy(false); }
    }}>
      <fieldset disabled={busy}>
        <label>Decision<select value={action} onChange={e=>setAction(e.target.value as keyof typeof labels)}>
          {Object.entries(labels).map(([key,name])=><option key={key} value={key}>{name}</option>)}
        </select></label>
        {editing && <>
          <label>Subject<input name="subject" required maxLength={600} value={text.subject}
            onChange={e=>setText({...text,subject:e.target.value})}/></label>
          <label>Reply body<textarea required name="body" rows={9} maxLength={8000} value={text.body}
            onChange={e=>setText({...text,body:e.target.value})}/></label>
          <Changes original={draft.subject+"\n"+draft.body} final={text.subject+"\n"+text.body}/>
        </>}
        <label>Reviewer ID<input name="reviewer" required maxLength={64} placeholder="Team identifier"/></label>
        <label>{action === "REJECT" ? "Rejection reason (required)" : "Feedback (optional)"}
          <textarea name="comments" rows={2} required={action==="REJECT"} maxLength={1000}/></label>
        {!offline && <p className="warning">Live learning extraction or optional quality scoring may incur Claude charges.</p>}
        {error && <p role="alert" className="warning">{error}</p>}
        <button className="primary">{busy ? "Saving…" : action==="REJECT" ? "Record rejection" : "Approve without sending"}</button>
      </fieldset>
    </form>
  </section>;
}
