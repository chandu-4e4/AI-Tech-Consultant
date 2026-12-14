import { randomUUID } from "node:crypto";
import { and, desc, eq, inArray, or } from "drizzle-orm";
import { inbox, type InboxDb } from "@/db";
import { feedback, learningEvents, learningMemories as rules } from "@/db/schema";
import { guidance, moderation, type Extraction } from "@/schemas/review";
import type { Triage } from "@/schemas/triage";
import { InputError, validate } from "./ingestion";
import { unsafeContent } from "./offlineTriage";

export type Memory = typeof rules.$inferSelect;
type Scope = Pick<Memory,"context"|"category"|"ruleSummary"|"id">;
export function contextFor(c: Triage) {
  return c.urgency === "CRITICAL" || c.urgency === "HIGH" ? "urgent" :
    ["FRUSTRATED","ANGRY"].includes(c.sentiment) ? "concern" : "standard";
}
export function issue(memory: Scope, others: Scope[]) {
  const matches = others.filter(m => m.id !== memory.id && m.category === memory.category &&
    m.context === memory.context);
  if (matches.some(m => m.ruleSummary === memory.ruleSummary)) return "DUPLICATE";
  if (matches.some(m => m.ruleSummary !== guidance.FACT_CHECK) && memory.ruleSummary !== guidance.FACT_CHECK) return "CONFLICT";
  return null;
}
export function listMemories(db = inbox(), category?: Memory["category"]) {
  const rows = db.select().from(rules).where(category ? eq(rules.category, category) : undefined)
    .orderBy(desc(rules.createdAt)).all();
  const events = db.select().from(learningEvents).orderBy(desc(learningEvents.version)).all();
  const current = rows.filter(m => m.state === "APPROVED" || m.state === "PENDING");
  return rows.map(m => ({ ...m, issue: issue(m, current), history: events.filter(e => e.memoryId === m.id) }));
}

export function eligible(db: InboxDb, c: Triage, allowlist: string[]) {
  const scope = and(eq(rules.state,"APPROVED"), eq(rules.kind,"STYLE"), eq(rules.context,contextFor(c)));
  const legacy = and(eq(rules.state,"LEGACY"), inArray(rules.id, allowlist));
  const selected = db.select().from(rules).where(and(eq(rules.category,c.category), eq(rules.isActive,true),
    or(scope, legacy))).orderBy(desc(rules.createdAt)).all();
  const managed = selected.filter(m => m.state === "APPROVED" && m.feedbackId &&
    [guidance.FORMAL,guidance.WARM,guidance.CONCISE].includes(m.ruleSummary));
  return (managed.length ? managed : selected.filter(m => m.state === "LEGACY" &&
    m.ruleSummary.length <= 500 && !unsafeContent(m.ruleSummary) &&
    !/[@<>$]|\d{7}|https?:|refund|authoriz|discount|payment|api.key|password|secret|price|policy/i.test(m.ruleSummary)))
    .slice(0,5).map(m => ({ id: m.id, rule: m.ruleSummary }));
}

export function moderate(id: string, action: string, input: unknown, db = inbox()) {
  const { reviewer, version } = validate(moderation, input);
  return db.transaction(tx => {
    const row = tx.select().from(rules).where(eq(rules.id,id)).get();
    if (!row) throw new InputError("Memory not found.",404);
    if (row.version !== version) throw new InputError("Stale version. Refresh this page.",409);
    const next = action === "approve" && row.state === "PENDING" ? "APPROVED" :
      action === "reject" && row.state === "PENDING" ? "REJECTED" :
      action === "undo" && row.state === "APPROVED" ? "INACTIVE" :
      action === "undo" && row.state === "INACTIVE" ? "APPROVED" : null;
    if (!next) throw new InputError("Invalid memory transition.",409);
    const active = next === "APPROVED";
    if (active) {
      if (!row.feedbackId || row.kind !== "STYLE" || ![guidance.FORMAL,guidance.WARM,guidance.CONCISE].includes(row.ruleSummary)) {
        throw new InputError("Only verified style options can be activated.",409);
      }
      const conflict = issue(row, tx.select().from(rules).where(eq(rules.state,"APPROVED")).all());
      if (conflict) throw new InputError(conflict + " with an active memory. Deactivate it first.",409);
    }
    const updated = tx.update(rules).set({ state: next, version: version+1, isActive: active,
      deactivatedAt: active ? null : new Date().toISOString() }).where(eq(rules.id,id)).returning().get();
    tx.insert(learningEvents).values({ id: randomUUID(), memoryId:id, action:next, reviewer, version:version+1 }).run();
    return updated;
  }, { behavior:"immediate" });
}

export type Feedback = typeof feedback.$inferSelect;
export function inferStyle(row: Feedback): Extraction {
  const comments = row.comments.normalize("NFKC").toLowerCase().replace(/[’‘]/g,"'").trim();
  const none: Extraction = {preference:"NONE",reason:"NO_SIGNAL",confidence:"LOW"};
  if (unsafeContent(comments) || /[<>@]|\b(password|secret|credentials?|api.key|token)\b/.test(comments)) return none;
  if (/\b(factual|inaccurate|incorrect|unsupported|wrong instructions|wrong price|product claim|unverified)\b/.test(comments))
    return {preference:"FACT_CHECK",reason:"FACTUAL_GAP",confidence:"MEDIUM"};

  if (comments) {
    // Scope negation to its clause. Never infer the opposite preference from a prohibition.
    const positive = new Set<Extraction["preference"]>();
    const mentioned = new Set<Extraction["preference"]>();
    const excluded = new Set<Extraction["preference"]>();
    if (/\b(?:unclear|not necessarily|maybe|perhaps|unsure|uncertain|either|possibly|might|not sure|or|sometimes|too formal|too warm|too brief|too concise|rather than|instead of|not only)\b|\?/.test(comments)) return none;
    const styles: [Extraction["preference"],RegExp][] = [
      ["FORMAL",/\b(?:formal|more professional|professional(?: business)? (?:tone|language|style|wording|greetings?)|businesslike|business language)\b/],
      ["WARM",/\b(?:warm|warmer|warmth|friendly|friendlier|welcoming|empathetic|personable)\b/],
      ["CONCISE",/\b(?:shorter|concise|brief|briefer|succinct|brevity|less verbose|to the point|too long|cut down|shorten|keep (?:it|replies|responses) short)\b/],
    ];
    for (const clause of comments.split(/[.;!,\n]+|\b(?:but|and|instead of|rather than)\b/)) {
      const negative = /\b(?:avoid|don't|do not|not|never|no|without|stop|remove|isn't|shouldn't|less(?! verbose))\b/.test(clause);
      for (const [key,pattern] of styles) {
        if (!pattern.test(clause)) continue;
        if (negative) { excluded.add(key); continue; }
        mentioned.add(key);
        if (/\b(?:use|prefer|make|keep|write|choose|adopt|sound|please|should|need|want|more|shorter|warmer|friendlier|shorten|too long|less verbose|be|aim for|stick to|switch to|maintain|go with|cut down)\b/.test(clause) ||
          /^(formal|warm|friendly|concise|brief)(?: tone| style)?$/.test(clause.trim())) positive.add(key);
      }
    }
    const [preference] = positive;
    if (positive.size !== 1 || mentioned.size !== 1 || !preference || excluded.has(preference)) return none;
    return {preference,reason:preference==="CONCISE"?"BREVITY":"TONE",confidence:"MEDIUM"};
  }
  // A rejection without explicit reusable guidance cannot teach a style.
  if (!row.finalBody || row.action === "REJECT") return none;
  const changed = (pattern:RegExp) => pattern.test(row.finalBody!) && !pattern.test(row.originalBody);
  if (changed(/^(Dear|Hello)\b/i)) return {preference:"FORMAL",reason:"GREETING",confidence:"MEDIUM"};
  if (changed(/^Hi\b/i)) return {preference:"WARM",reason:"GREETING",confidence:"MEDIUM"};
  if (row.finalBody.length < row.originalBody.length * 0.6)
    return {preference:"CONCISE",reason:"BREVITY",confidence:"MEDIUM"};
  return none;
}
