import Link from "next/link";
import { BrainCircuit, CalendarClock, CheckCircle2, FilePenLine, Inbox, MailOpen,
  RefreshCw, Search, ShieldCheck, UserRoundCheck, X } from "lucide-react";
import { queue, type Queue } from "@/schemas/inbox";
import { healthReport } from "@/services/health";
import { mailbox } from "@/services/mailbox";
import EmptyInbox from "@/components/EmptyInbox";

export const dynamic = "force-dynamic";
const views = {
  inbox: { label: "Inbox", icon: Inbox },
  drafts: { label: "Drafts", icon: FilePenLine },
  review: { label: "Needs review", icon: UserRoundCheck },
  followups: { label: "Follow-ups", icon: CalendarClock },
  closed: { label: "Closed", icon: CheckCircle2 },
} satisfies Record<Queue, { label: string; icon: typeof Inbox }>;

type Params = Record<string, string | string[] | undefined>;
export default async function Page({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  const view = queue.catch("inbox").parse(params.view);
  const term = typeof params.q === "string" ? params.q.trim().slice(0, 160) : "";
  const report = await healthReport();
  if (!report.success) return <main className="empty" role="alert">
    <h2>{report.message}</h2><p>{report.error.details}</p><Link href="/">Retry</Link>
  </main>;
  const brain = report.data.knowledge_brain;
  const { totals, rows } = mailbox(view, term);
  const label = views[view].label;
  const query = new URLSearchParams({ view, q: term });
  return <div className="workspace">
    <aside>
      <header className="brand"><span><MailOpen size={22}/></span>
        <div>Inbox Agent<small>AI Tech Consultant</small></div>
      </header>
      <div className="eyebrow">Mailbox</div>
      <nav aria-label="Mailbox">
        {queue.options.map(key => {
          const { icon: Icon, label: name } = views[key];
          return <a key={key} aria-current={view === key ? "page" : undefined} href={"?view=" + key}>
            <Icon size={18}/>{name}<span>{totals[key]}</span>
          </a>;
        })}
      </nav>
      <footer>
        <div className="eyebrow">Connection</div>
        <div className="connection"><BrainCircuit size={20}/>Knowledge Brain</div>
        <span className={brain.online ? "online" : "offline"}>
          {brain.online ? "Connected ? " + brain.articles + " articles" : "Unavailable"}
        </span>
      </footer>
    </aside>
    <main>
      <header className="top">
        <h1>{label}</h1>
        <div className="flex items-center gap-3 flex-wrap">
          {report.data.offline_mock_mode && <b className="mock">OFFLINE MOCK MODE</b>}
          <span className="pill"><ShieldCheck size={16}/>Auto-send off</span>
        </div>
      </header>
      {!brain.online && <p className="warning" role="status">Knowledge Brain is unavailable. You can still browse saved email.</p>}
      <section aria-label={label}>
        <div className="toolbar">
          <form role="search" method="get">
            <input type="hidden" name="view" value={view}/>
            <Search size={18}/>
            <input aria-label="Search sender or subject" name="q" maxLength={160}
              defaultValue={term} placeholder="Search sender or subject"/>
            {term && <a aria-label="Clear search" href={"?view=" + view}><X size={16}/></a>}
          </form>
          <span className="counter">{rows.length === 50 ? "Latest 50" : rows.length} {rows.length === 1 ? "message" : "messages"}</span>
          <a className="refresh" href={"?" + query.toString()} aria-label="Refresh mailbox" title="Refresh mailbox"><RefreshCw size={16}/></a>
        </div>
        {rows.length === 0 ? <EmptyInbox label={label} search={!!term}/> :
          rows.map(row => <details key={row.id}>
            <summary><strong>{row.senderName}</strong><span>{row.subject}</span>
              <small>{row.status.toLowerCase().replaceAll("_", " ")}</small></summary>
            <p>{row.senderEmail} ? {row.receivedAt}</p>
            <article>{row.body}</article>
          </details>)}
      </section>
    </main>
  </div>;
}
