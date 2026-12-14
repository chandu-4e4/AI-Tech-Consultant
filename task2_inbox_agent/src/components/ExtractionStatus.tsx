"use client";

import { useState } from "react";
import type { ExtractionInfo } from "@/services/review";
import RetryLearning from "./RetryLearning";

export default function ExtractionStatus({ info,offline }: {info:ExtractionInfo;offline:boolean}) {
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  if (!info) return <p role="status">Learning · Skipped · No extraction attempt</p>;
  const {feedbackId,attempt,history,state,outcome,candidate}=info;
  return <div className="extraction">
    <p role="status">Learning · {outcome==="PENDING" && candidate!=="PENDING" ? "Candidate created" : outcome ?? state} · Attempt {attempt} · {state}</p>
    {candidate && <small>Candidate · {candidate}</small>}
    {info.extractor && <small>{info.extractor}</small>}
    {history.length>0 && <details><summary>Extraction history</summary>
      {history.map(item=><p key={item.id}>Attempt {item.attempt} · {item.state} · {item.outcome ?? "Interrupted"}
        <small>{item.extractor ?? "Legacy"} · {item.action} {item.reviewer && "by "+item.reviewer} · {item.createdAt}</small></p>)}
    </details>}
    {info.retryable && <RetryLearning id={feedbackId} attempt={attempt} offline={offline}/>}
    {info.reevaluable && <form className="review-form" onSubmit={async e=>{
      e.preventDefault();
      if (busy || !window.confirm("Re-evaluate this saved feedback once with the corrected offline extractor? Any new candidate will require approval. The original review stays unchanged.")) return;
      const reviewer = new FormData(e.currentTarget).get("reviewer");
      setBusy(true); setError("");
      try {
        const res=await fetch("/api/v1/feedback/"+feedbackId+"/reevaluate",{
          method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({reviewer,attempt})});
        if (res.ok) location.reload();
        else setError((await res.json()).message);
      } catch {setError("Refresh to check the extraction history before retrying.");}
      finally {setBusy(false);}
    }}>
      <label>Reviewer ID<input name="reviewer" maxLength={64} required/></label>
      <button type="submit" className="secondary" disabled={busy}>{busy?"Checking…":"Re-evaluate feedback offline"}</button>
      {error && <p role="alert">{error}</p>}
    </form>}
  </div>;
}
