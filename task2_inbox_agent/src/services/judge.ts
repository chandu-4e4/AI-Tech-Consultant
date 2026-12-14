import type { InboxDb } from "@/db";
import { reset } from "./autonomy";
import { grades } from "@/db/schema";
import { ClaudeRouter } from "@/lib/claudeRouter";
import type { Settings } from "@/lib/config";
import type { DraftMeta } from "@/schemas/draft";
import type { Triage } from "@/schemas/triage";
import type { Feedback } from "./learning";
import { unsafeContent, redact } from "./offlineTriage";
import { recordCalls } from "./telemetry";

export async function gradeReview(db: InboxDb, config: Settings, row: Feedback, c: Triage, meta: DraftMeta) {
  if (!config.INBOX_REVIEW_JUDGE || config.OFFLINE_MOCK_MODE || !config.ANTHROPIC_API_KEY ||
      row.mode !== "LIVE" || meta.warnings.includes("INJECTION_RISK")) return;
  const context = {
    intent:redact(c.customer_intent), sentiment:c.sentiment, category:c.category,
    draft:redact(row.originalBody), evidence:meta.citations.slice(0,2).map(s=>redact(s.snippet).slice(0,900)),
    open:meta.unanswered.slice(0,5).map(q=>redact(q).slice(0,500)),
  };
  if (unsafeContent(JSON.stringify(context))) return;
  const router = new ClaudeRouter(config);
  const scores = await router.grade(context).catch(()=>null);
  db.transaction(tx=>{
    recordCalls(tx,router.calls);
    const trace=router.calls[0];
    if (scores && trace?.success && trace.mode==="LIVE") {
      if(Math.min(scores.accuracy,scores.tone)<4) reset(tx,c.category,"Quality drop / "+row.id);
      tx.insert(grades).values({feedbackId:row.id,...scores,model:trace.model,promptVersion:trace.version}).run();
    }
  });
}
