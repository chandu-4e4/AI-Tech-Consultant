"use client";
import { useState } from "react";
import type { Memory } from "@/services/learning";

export default function MemoryActions({ id, version, state, kind }: Pick<Memory,"id"|"version"|"state"|"kind">) {
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  if (state === "LEGACY" || state === "REJECTED") return null;
  return <form className="review-form" onSubmit={async event=>{
    event.preventDefault();
    const action = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value");
    if (!action || busy) return;
    const reviewer = new FormData(event.currentTarget).get("reviewer");
    setBusy(true);
    try {
      const response = await fetch("/api/v1/learnings/"+id+"/"+action,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({version,reviewer})});
      if (response.ok) location.reload();
      else setError((await response.json()).message);
    } catch { setError("Refresh to confirm the current memory state."); }
    finally { setBusy(false); }
  }}>
    <label>Reviewer ID<input name="reviewer" required maxLength={64}/></label>
    <div className="flex gap-3 flex-wrap">
    {state==="PENDING" ? <>
      {kind==="STYLE" && <button disabled={busy} className="primary" value="approve">Approve preference</button>}
      <button disabled={busy} className="secondary" value="reject">Reject candidate</button>
    </> : <button disabled={busy} className="secondary" value="undo">{state==="APPROVED"?"Deactivate":"Reactivate"}</button>}
    </div>
    {error && <p role="alert" className="warning">{error}</p>}
  </form>;
}
