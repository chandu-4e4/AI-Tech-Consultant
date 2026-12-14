import { diffChars } from "diff";
import { inbox } from "@/db";
import { desc, eq } from "drizzle-orm";
import { feedback, grades } from "@/db/schema";
import { categories } from "@/schemas/inbox";

export function normalized(text: string, signature = "") {
  const value = text.replace(/\r\n?/g, "\n").replace(/[ \t]+$/gm, "").trimEnd();
  const suffix = "\n\n" + signature.trimEnd();
  return signature && value.endsWith(suffix) ? value.slice(0, -suffix.length).trimEnd() : value;
}

// Insertion + deletion count divided by the combined normalized lengths.
export function ratio(a: string, b: string) {
  if (a === b) return 0;
  const changes = diffChars(a, b, { maxEditLength: 2048 });
  if (!changes) {
    // Bit-parallel longest common subsequence for large rewrites.
    const masks = new Map<string,bigint>();
    let bit = 1n;
    for (const ch of a) {
      masks.set(ch,(masks.get(ch) ?? 0n) | bit);
      bit <<= 1n;
    }
    let state = 0n;
    for (const ch of b) {
      const x = state | (masks.get(ch) ?? 0n);
      state = x & ~(x - ((state << 1n) | 1n));
    }
    const common = state.toString(2).replaceAll("0","").length;
    return 1 - 2 * common / ([...a].length + [...b].length);
  }
  return changes.reduce((n, c) => n + (c.added || c.removed ? c.count : 0), 0) / ([...a].length + [...b].length);
}

type Row = Pick<typeof feedback.$inferSelect, "category"|"distance"|"action"|"memoryIds"|"mode"|"createdAt"> & {accuracy:number|null;tone:number|null};
export function summarize(rows: Row[]) {
  const count = (action: Row["action"]) => rows.filter(r => r.action === action).length;
  const accepted = count("ACCEPT");
  const distances = rows.flatMap(r => r.distance === null ? [] : [r.distance]);
  const scores = rows.flatMap(r => r.accuracy === null || r.tone === null ? [] : [(r.accuracy+r.tone)/10]);
  return { judge_count:scores.length, judge_score:scores.length ? scores.reduce((a,b)=>a+b,0)/scores.length : null,
    reviewed: rows.length, accepted, edited: count("EDIT"), rewritten: count("REWRITE"), rejected: count("REJECT"),
    acceptance_rate: rows.length ? accepted / rows.length : null,
    mean_distance: distances.length ? distances.reduce((a,b) => a+b,0) / distances.length : null };
}

export function quality(db = inbox(), cutoff?: string) {
  const rows = db.select({ action: feedback.action, category: feedback.category, distance: feedback.distance,
    memoryIds: feedback.memoryIds, mode: feedback.mode, createdAt: feedback.createdAt,
    accuracy:grades.accuracy,tone:grades.tone }).from(feedback).leftJoin(grades,eq(grades.feedbackId,feedback.id))
    .orderBy(desc(feedback.createdAt),desc(feedback.id)).all();
  function compare(group: Row[]) {
    const after = (r: Row) => cutoff ? r.createdAt >= cutoff : r.memoryIds.length > 0;
    return { ...summarize(group), latest_20:summarize(group.slice(0,20)), before: summarize(group.filter(r => !after(r))), after: summarize(group.filter(after)) };
  }
  return { ...compare(rows), cutoff: cutoff ?? null,
    categories: categories.map(category => ({ category, ...compare(rows.filter(r => r.category === category)) })),
    modes: ["LIVE","OFFLINE MOCK MODE","LOCAL FALLBACK"].map(mode => ({ mode, ...compare(rows.filter(r => r.mode === mode)) })) };
}
