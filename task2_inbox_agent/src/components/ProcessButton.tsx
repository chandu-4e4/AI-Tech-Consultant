"use client";

import { useState } from "react";
import { Play } from "lucide-react";

export default function ProcessButton({ id, offline, draft }: { id?: string; draft?: boolean; offline: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [summary, setSummary] = useState("");
  async function processMail() {
    const scope = draft ? "an unsent reply draft" : id ? "this email" : "up to 10 oldest received emails across all views";
    const mode = offline ? "Offline simulation. Product questions use the offline Knowledge Brain." :
      "Live mode may incur Claude API charges. Missing credentials require human review.";
    if (!window.confirm((draft ? "Generate " : "Process ") + scope + "? " + mode + " No email will be sent.")) return;
    setBusy(true);
    setError("");
    try {
      const path = id ? encodeURIComponent(id) + (draft ? "/draft" : "/process") : "process-pending";
      const response = await fetch("/api/v1/emails/" + path, { method: "POST" });
      const result = await response.json();
      if (!response.ok || !result.success) {
        setError(result.message || "Processing failed.");
        return;
      }
      if (id) {
        location.reload();
      } else {
        const { triaged, review, skipped, failed } = result.data;
        setSummary(triaged + " triaged · " + review + " for review · " + skipped + " skipped · " + failed + " failed");
      }
    } catch {
      setError("Processing could not be confirmed. Refresh to check the email status.");
    } finally { setBusy(false); }
  }
  return <div className="processing">
    <button className="secondary" disabled={busy} onClick={processMail}>
      <Play size={15}/>{draft ? busy ? "Generating draft..." : "Generate Draft" : busy ? "Processing…" : id ? "Process Email" : "Process Pending Emails"}
    </button>
    {error && <p className="warning" role="alert">{error}</p>}
    {summary && <dialog ref={node => { if (node && !node.open) node.showModal(); }}
      onCancel={() => location.reload()} aria-label="Batch results">
      <h2>Batch complete</h2><p role="status">{summary}</p>
      <button className="primary" onClick={() => location.reload()}>Refresh mailbox</button>
    </dialog>}
  </div>;
}
