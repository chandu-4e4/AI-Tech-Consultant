import Link from "next/link";
import { extractionOverview } from "@/services/review";
import { inbox } from "@/db";
import { z } from "zod";
import { settings } from "@/lib/config";
import ExtractionStatus from "@/components/ExtractionStatus";
import { Controls } from "@/components/Delivery";
import { overview } from "@/services/autonomy";
import { feedback, drafts } from "@/db/schema";
import { desc } from "drizzle-orm";
import { display } from "@/components/Knowledge";
import MemoryActions from "@/components/MemoryActions";
import { listMemories } from "@/services/learning";
import { quality, type summarize } from "@/services/quality";

export const dynamic = "force-dynamic";
function percent(rate:number|null) { return rate===null ? "—" : (rate*100).toFixed(1)+"%"; }
function Counts({ label, stats }: {label:string;stats:ReturnType<typeof summarize>}) {
  return <tr><th>{label}</th><td>{stats.reviewed}</td><td>{stats.accepted}</td><td>{stats.edited}</td>
    <td>{stats.rewritten}</td><td>{stats.rejected}</td><td>{percent(stats.acceptance_rate)}</td>
    <td>{stats.mean_distance?.toFixed(3) ?? "—"}</td>
    <td>{percent(stats.judge_score)} ({stats.judge_count})</td></tr>;
}
export default async function Learnings({ searchParams }: { searchParams:Promise<{date?:string}> }) {
  const date = z.iso.date().safeParse((await searchParams).date);
  const cutoff = date.success ? date.data+"T00:00:00.000Z" : undefined;
  const before = cutoff ? "Before "+date.data : "Without guidance";
  const after = cutoff ? "From "+date.data : "With guidance";
  const db = inbox();
  const stats = quality(db,cutoff);
  const config = settings();
  const offline = config.OFFLINE_MOCK_MODE || !config.ANTHROPIC_API_KEY;
  const snapshot=overview(db,config);
  const sent=new Set(db.select().from(drafts).all().filter(d=>d.sentAt).map(d=>d.id));
  const memories = listMemories(db);
  const history = db.select().from(feedback).orderBy(desc(feedback.createdAt)).all();
  const byId = new Map(history.map(row=>[row.id,row]));
  return <main className="quality">
    <Link href="/">← Inbox</Link>
    <header className="top"><h1>Learning &amp; quality</h1><span className="pill">{snapshot.categories.some(s=>s.status==="ACTIVE")?"Auto-send active":"Auto-send off"}</span></header>
    <p>Review decisions only. No deliveries or autonomy credit. Compare drafts with and without applied guidance.</p>
    <form className="compare-form" method="get">
      <label>Compare reviews before and after this date (UTC)
        <input type="date" name="date" defaultValue={date.data} required/>
      </label>
      <button className="secondary">Compare</button>
      {cutoff && <Link href="/learnings">Compare by guidance instead</Link>}
    </form>
    <div className="metric-table" tabIndex={0} aria-label="Quality by review group"><table>
      <thead><tr>{["Group","Reviewed","Unchanged","Edited","Independent","Rejected","Acceptance","Mean distance","Live judge (n)"].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody><Counts label="All reviews" stats={stats}/>
        <Counts label={before} stats={stats.before}/><Counts label={after} stats={stats.after}/>
        {stats.modes.map(r=><Counts key={r.mode} label={r.mode} stats={r}/>)}
        {stats.categories.map(r=><Counts key={r.category} label={display(r.category)} stats={r}/>)}
      </tbody>
    </table></div>
    <small>Acceptance uses all reviewed drafts. Mean distance excludes rejections. Group differences alone do not establish improvement.</small>
    <details className="triage"><summary>Latest 20 decisions by category</summary>
      <div className="metric-table"><table><thead><tr>
        {["Category","Reviewed","Unchanged","Edited","Independent","Rejected","Acceptance","Mean distance","Live judge (n)"].map(h=><th key={h}>{h}</th>)}
      </tr></thead><tbody>
        {stats.categories.map(r=><Counts key={r.category} label={display(r.category)} stats={r.latest_20}/>)}
      </tbody></table></div>
    </details>
    <details className="triage"><summary>Before and after by category</summary>
      <div className="metric-table"><table><thead><tr>
        <th>Category</th><th>{before} · n</th><th>Acceptance</th><th>Distance</th>
        <th>{after} · n</th><th>Acceptance</th><th>Distance</th>
      </tr></thead><tbody>
      {stats.categories.map(r=><tr key={r.category}>
        <th>{display(r.category)}</th><td>{r.before.reviewed}</td><td>{percent(r.before.acceptance_rate)}</td>
        <td>{r.before.mean_distance?.toFixed(3) ?? "—"}</td>
        <td>{r.after.reviewed}</td><td>{percent(r.after.acceptance_rate)}</td>
        <td>{r.after.mean_distance?.toFixed(3) ?? "—"}</td>
      </tr>)}
      </tbody></table></div>
    </details>
    <Controls summary={snapshot}/>
    <h2>Learning candidates and memories</h2>
    <p>Style preferences affect future drafts only. Product corrections need verification in Knowledge Brain.</p>
    {!memories.length && <p className="triage">No learning candidates yet.</p>}
    {memories.map(m=>{
      const source = m.feedbackId ? byId.get(m.feedbackId) : null;
      return <section className="triage" key={m.id}>
        <span className="state">{display(m.state)}</span> · {display(m.category)} · {m.context ?? "Legacy configuration"} · v{m.version}
        <h3>{m.ruleSummary}</h3>
        {m.issue && <p className="warning">{display(m.issue)} in this context</p>}
        {m.kind==="FACT_CHECK" && <p>Factual review only. This cannot be activated as a product fact.</p>}
        {source && <>
          <p>{m.reason && display(m.reason)} · {m.confidence} · {m.model} · extract_learning {m.promptVersion} · {m.mode}</p>
          <a href={"/?email="+source.emailId}>Source feedback · {source.id}</a>
          <p>{source.reviewer} · {source.createdAt} · {source.comments}</p>
        </>}
        {m.history.map(e=><small key={e.id}>{display(e.action)} by {e.reviewer} · {e.createdAt}</small>)}
        <MemoryActions id={m.id} version={m.version} state={m.state} kind={m.kind}/>
      </section>;
    })}
    <h2>Review history</h2>
    {!history.length && <p>No decisions yet.</p>}
    {extractionOverview(history,db).map(({row,info})=>{
      return <div className="history-link" key={row.id}>
        <a href={"/?email="+row.emailId}>{display(row.action)} · {row.originalSubject}</a>
        <small>{row.reviewer} · {row.createdAt} · {row.mode} · {sent.has(row.draftId)?"Delivered":"Unsent"}</small>
        <ExtractionStatus info={info} offline={offline}/>
      </div>;
    })}
  </main>;
}
