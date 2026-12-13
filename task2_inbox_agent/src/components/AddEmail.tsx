"use client";

import { useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Plus, Upload, X } from "lucide-react";
import { maxBytes, resultSchema, type ImportResult } from "@/schemas/ingestion";

function localTime() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export default function AddEmail() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<"manual" | "bulk">("manual");
  const [time, setTime] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ImportResult>();
  const router = useRouter();

  function show(next: typeof mode) {
    setMode(next);
    setTime(localTime());
    setResult(undefined);
    setError("");
    dialog.current?.showModal();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setPending(true);
    setError("");
    setResult(undefined);
    try {
      const file = data.get("file");
      if (file instanceof File && file.size > maxBytes) {
        setError("Choose a file no larger than 2 MiB.");
        return;
      }
      const manual = mode === "manual";
      const response = await fetch("/api/v1/emails" + (manual ? "" : "/import"), {
        method: "POST",
        headers: manual ? { "Content-Type": "application/json" } : undefined,
        body: manual ? JSON.stringify({
          ...Object.fromEntries(data),
          received_at: new Date(String(data.get("received_at"))).toISOString(),
        }) : data,
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) {
        setError(payload.message || "Unable to save. Check your data.");
        return;
      }
      const summary = resultSchema.parse(payload.data);
      setResult(summary);
      if (summary.imported) router.refresh();
      if (!summary.invalid) form.reset();
    } catch {
      setError("Unable to confirm the result. Check the inbox or retry safely.");
    } finally { setPending(false); }
  }

  return <>
    <button className="secondary" onClick={() => show("bulk")}><Upload size={16}/>Import</button>
    <button className="primary" onClick={() => show("manual")}><Plus size={17}/>Add Email</button>
    <dialog aria-labelledby="entry-title" ref={dialog} onCancel={e => { if (pending) e.preventDefault(); }}
      onClose={() => dialog.current?.querySelector("form")?.reset()}>
      <header><h2 id="entry-title">{mode === "manual" ? "Add Email" : "Import emails"}</h2>
        <button disabled={pending} aria-label="Close" onClick={() => dialog.current?.close()}><X size={20}/></button>
      </header>
      <form className="entry" onSubmit={submit} key={mode + time}>
        {mode === "manual" ? <>
          <div className="sender-fields">
            <label>Sender name<input name="sender_name" required maxLength={120}/></label>
            <label>Sender email<input type="email" name="sender_email" required maxLength={254}/></label>
          </div>
          <label>Subject<input name="subject" required maxLength={500}/></label>
          <label>Message body<textarea name="body" required maxLength={50000} rows={6}/></label>
          <label>Received date and time (local)
            <input name="received_at" type="datetime-local" defaultValue={time} required/>
          </label>
        </> : <>
          <p>Choose a UTF-8 JSON array or CSV with up to 500 emails and a maximum size of 2 MiB.</p>
          <div className="templates">
            <a href="/templates/emails.json" download>JSON template</a>
            <a href="/templates/emails.csv" download>CSV template</a>
          </div>
          <p>Use sender_name, sender_email, subject, body and received_at. Include a time zone, for example 2026-12-13T09:30:00+05:30.</p>
          <label>File<input type="file" name="file" required accept=".json,.csv"/></label>
        </>}
        {error && <p role="alert" className="warning">{error}</p>}
        {result && <div role="status" className="result">
          <strong>{result.imported} imported · {result.duplicates} duplicate · {result.invalid} invalid</strong>
          {result.issues.length > 0 && <ul>{result.issues.map(i =>
            <li key={i.row}>Record {i.row}: {i.message}</li>)}</ul>}
          <a href={result.id ? "/?email=" + result.id : "/"}>View {result.id ? "message" : "inbox"}</a>
        </div>}
        <div className="actions">
          <button className="secondary" disabled={pending} type="button" onClick={() => dialog.current?.close()}>
            {result ? "Done" : "Cancel"}
          </button>
          <button className="primary" type="submit" disabled={pending}>
            {pending ? "Saving…" : mode === "manual" ? "Save email" : "Import file"}
          </button>
        </div>
      </form>
    </dialog>
  </>;
}
