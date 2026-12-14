"use client";
import { useState } from "react";

export default function RetryLearning({ id, attempt, offline }: {id:string;attempt:number;offline:boolean}) {
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  return <>
    <button type="button" className="secondary" disabled={busy} onClick={async()=>{
      if (busy || !window.confirm("Retry extraction from this saved review? " +
          (offline ? "Offline simulation." : "This may incur Claude charges."))) return;
      setBusy(true);
      try {
        const res = await fetch("/api/v1/feedback/"+id+"/retry",{method:"POST",
          headers:{"Content-Type":"application/json"},body:JSON.stringify({attempt})});
        if (res.ok) location.reload();
        else setError((await res.json()).message);
      } catch { setError("Refresh to check extraction status."); }
      finally { setBusy(false); }
    }}>{busy ? "Extracting…" : "Retry learning"}</button>
    {error && <p role="alert">{error}</p>}
  </>;
}
