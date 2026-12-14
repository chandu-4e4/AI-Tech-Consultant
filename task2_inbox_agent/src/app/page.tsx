import Link from "next/link";
import { BrainCircuit, CalendarClock, CheckCircle2, FilePenLine, Inbox, MailOpen,
  ShieldCheck, UserRoundCheck } from "lucide-react";
import { active } from "@/services/autonomy";
import { inbox } from "@/db";
import { categoryAutonomy } from "@/db/schema";
import { settings } from "@/lib/config";
import { queue, type Queue } from "@/schemas/inbox";
import { healthReport } from "@/services/health";
import { mailbox } from "@/services/mailbox";
import ProcessButton from "@/components/ProcessButton";
import AddEmail from "@/components/AddEmail";
import MailList from "@/components/MailList";
import { emailId, listQuery } from "@/schemas/ingestion";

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
  const fields = Object.fromEntries(Object.entries(params).filter(([, value]) => value !== ""));
  const query = listQuery.safeParse({ ...fields, view });
  const selected = emailId.optional().safeParse(fields.email);
  if (!query.success || !selected.success) return <main className="empty" role="alert">
    <h2>Invalid message or filters</h2><Link href="/">Return to inbox</Link>
  </main>;
  const report = await healthReport();
  if (!report.success) return <main className="empty" role="alert">
    <h2>{report.message}</h2><p>{report.error.details}</p><Link href="/">Retry</Link>
  </main>;
  const brain = report.data.knowledge_brain;
  const data = mailbox(query.data);
  const label = views[view].label;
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
            <Icon size={18}/>{name}<span>{data.totals[key]}</span>
          </a>;
        })}
        <a href="/learnings"><ShieldCheck size={18}/>Learning &amp; quality</a>
      </nav>
      <footer>
        <div className="eyebrow">Connection</div>
        <div className="connection"><BrainCircuit size={20}/>Knowledge Brain</div>
        <span className={brain.online ? "online" : "offline"}>
          {brain.online ? "Connected · " + brain.articles + " articles" : "Unavailable"}
        </span>
      </footer>
    </aside>
    <main>
      <header className="top">
        <h1>{label}</h1>
        <div className="flex items-center gap-3 flex-wrap">
          {report.data.offline_mock_mode && <b className="mock">OFFLINE MOCK MODE</b>}
          <span className="pill"><ShieldCheck size={16}/>{inbox().select().from(categoryAutonomy).all().some(s=>active(s,settings()))?"Auto-send active":"Auto-send off"}</span>
          {!selected.data && <ProcessButton offline={report.data.offline_mock_mode}/>}
          <AddEmail/>
        </div>
      </header>
      {!brain.online && <p className="warning" role="status">Knowledge Brain is unavailable. You can still browse saved email.</p>}
      <MailList offline={report.data.offline_mock_mode} label={label} query={query.data} data={data} selected={selected.data}/>
    </main>
  </div>;
}
