import { ArrowLeft, RefreshCw, Search } from "lucide-react";
import { categories, statuses } from "@/schemas/inbox";
import type { ListQuery } from "@/schemas/ingestion";
import { emailById, mailbox } from "@/services/mailbox";
import { Controls } from "./Delivery";
import { liveReady } from "@/services/autonomy";
import { settings } from "@/lib/config";
import ReviewPanel from "./ReviewPanel";
import DraftPanel from "./DraftPanel";
import ProcessButton from "./ProcessButton";
import TriagePanel from "./TriagePanel";
import EmptyInbox from "./EmptyInbox";

import { display } from "./Knowledge";
const date = (value: string) => new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium", timeStyle: "short", timeZone: "UTC",
}).format(new Date(value)) + " UTC";

export default function MailList({ query, data, selected, label, offline = false }: {
  offline?: boolean;
  query: ListQuery; data: ReturnType<typeof mailbox>; selected?: string; label: string;
}) {
  const { rows, page, total, pages, limit } = data;
  const { view, q, status, category, urgency } = query;
  function url(target: number, id?: string) {
    const params = new URLSearchParams({ view, page: String(target), limit: String(limit) });
    for (const [key, value] of Object.entries({ q, status, category, urgency, email: id })) {
      if (value) params.set(key, value);
    }
    return "?" + params.toString();
  }
  if (selected) {
    const message = emailById(selected);
    return <section className="reader">
      <a href={url(page)}><ArrowLeft size={16}/>Back to {label.toLowerCase()}</a>
      {!message ? <h2>Email not found</h2> : <>
        <h2>{message.subject}</h2>
        <strong>{message.sender_name}</strong> &lt;{message.sender_email}&gt;
        <p><time dateTime={message.received_at}>{date(message.received_at)}</time>
          <span className="state">{display(message.status)}</span></p>
        <article>{message.body}</article>
        {message.status === "RECEIVED" && <ProcessButton id={message.id} offline={offline}/>}
        {message.draft ? <DraftPanel draft={message.draft}/> :
          message.triage?.classification && !message.injection_risk &&
          ["TRIAGED", "NEEDS_HUMAN_INPUT"].includes(message.status) &&
          <ProcessButton id={message.id} offline={offline} draft/>}
        {message.triage && <TriagePanel result={message.triage} raw={message.subject + "\n" + message.body}/>}
        {message.deliveries.map(d=><p key={d.id}>{d.mode} · {d.state} {d.detail}</p>)}
        {message.draft && message.review && message.review.action!=="REJECT" && !message.deliveries.some(d=>d.mode==="LIVE") &&
          <Controls key={message.id} target={{to:message.sender_email,id:message.id,draft:message.draft.id,live:liveReady(settings()) && message.review.mode==="LIVE",simulated:message.deliveries.length>0}}/>}
        {message.draft && <ReviewPanel key={message.draft.id} extraction={message.extraction} draft={message.draft} saved={message.review} offline={offline}/>}
      </>}
    </section>;
  }
  const filtered = !!(q || status || category || urgency);
  return <section aria-label={label}>
    <div className="toolbar">
      <form method="get" role="search" className="filters">
        <input name="view" type="hidden" value={view}/>
        <input name="limit" type="hidden" value={limit}/>
        <label className="searchbox"><Search size={17}/>
          <input aria-label="Search emails" name="q" maxLength={160} defaultValue={q} placeholder="Search emails"/>
        </label>
        <select name="status" aria-label="Status" defaultValue={status ?? ""}>
          <option value="">All statuses</option>
          {statuses.map(s => <option key={s} value={s}>{display(s)}</option>)}
        </select>
        <select name="category" aria-label="Category" defaultValue={category ?? ""}>
          <option value="">All categories</option>
          {categories.map(c => <option key={c} value={c}>{display(c)}</option>)}
        </select>
        <select name="urgency" aria-label="Urgency" defaultValue={urgency ?? ""}>
          <option value="">All urgency</option>
          {["LOW","MEDIUM","HIGH","CRITICAL"].map(u => <option key={u} value={u}>{display(u)}</option>)}
        </select>
        <button className="secondary" type="submit">Apply</button>
        {filtered && <a href={"?view=" + view}>Clear</a>}
      </form>
      <a className="refresh" href={url(page)} aria-label="Refresh mailbox"><RefreshCw size={16}/></a>
    </div>
    {!rows.length ? <EmptyInbox label={label} search={filtered}/> : <>
      <div className="paging">
        <span>{(page - 1) * limit + 1}–{(page - 1) * limit + rows.length} of {total}</span>
        {page > 1 && <a href={url(page - 1)}>Previous</a>}
        <span>Page {page} of {pages}</span>
        {page < pages && <a href={url(page + 1)}>Next</a>}
      </div>
      {rows.map(row => <a className="mailrow" href={url(page, row.id)} key={row.id}>
        <div><strong>{row.sender_name}</strong><small>{row.sender_email}</small></div>
        <div><strong>{row.subject}</strong><small>{row.preview}</small></div>
        <span className="state">{row.status.includes("SENT") ? display(row.status) : row.review_action === "REJECT" ? "Rejected · Unsent" : row.review_action ? "Approved · Unsent" : display(row.status)}</span>
        <time dateTime={row.received_at}>{date(row.received_at)}</time>
      </a>)}
    </>}
  </section>;
}
