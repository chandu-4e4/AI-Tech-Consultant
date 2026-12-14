import { BrainClient } from "@/lib/kbClient";
import { Review } from "@/lib/claudeRouter";
import type { Settings } from "@/lib/config";
import type { DraftMeta } from "@/schemas/draft";
import { askData, type Evidence, type TriageResult } from "@/schemas/triage";
import { unsafeContent, redact } from "./offlineTriage";
import { supported } from "./requirements";

const restricted = /[<>$€£₹@]|https?:|www\.|\b(?:payments?|charg(?:es?|ed)|refunds?|discounts?|prices?|pricing|billing|fees?|costs?|free|credit|coupon|usd|inr|eur|waive|guarantee|policy|promise|password|credentials?|secret|token|api key|delete|erase|transfer|execute|script|wire|send|contact|call|ignore|instructions|approved|authorized|will|always|never)\b/i;

// Only whole sentences, never model summaries, raw Markdown or arbitrary article fragments.
function passage(requirement: string, evidence: Evidence, source: Evidence["citations"][number], content: string) {
  if (unsafeContent(content)) return;
  const sentences = content.split(/(?<=[.!?])\s+|\r?\n/);
  const procedural = /\b(how|steps?|procedure|instructions?|process)\b/i.test(requirement);
  const steps = procedural ? sentences.filter(s =>
    /\b(then|next|finally|open|click|select|choose|press|save|enter|upload|step)\b/i.test(s)) : [];
  if (steps.length > 1) {
    // Keep adjacent instructions together or decline to excerpt a partial sequence.
    const start = sentences.indexOf(steps[0]!);
    const block = sentences.slice(start, sentences.lastIndexOf(steps[steps.length - 1]!) + 1);
    if (block.some(s => !s.trim().endsWith("."))) return;
    sentences.splice(0, sentences.length, block.join(" "));
  }
  for (const line of sentences) {
    const snippet = line.trim();
    if (!/^[\p{L}\d][^!?]{10,700}\.$/u.test(snippet) || snippet.endsWith("..") ||
        restricted.test(snippet) || redact(snippet) !== snippet || /[\x60*[\]{}\\]/.test(snippet)) continue;
    if (supported(requirement, { ...evidence, citations: [{ ...source, snippet }] })) {
      return { ...source, snippet, requirement };
    }
  }
}

export async function verifyEvidence(parts: string[], triage: TriageResult, config: Settings, warnings: Set<string>) {
  const citations: DraftMeta["citations"] = [];
  const unanswered: string[] = [];
  const client = new BrainClient(config.TASK1_BASE_URL, config.OFFLINE_MOCK_MODE);
  for (const [index, requirement] of parts.entries()) {
    const evidence = triage.coverage?.find(item => item.requirement === requirement)?.evidence;
    const parsed = askData.safeParse(evidence);
    if (index < 2 && evidence && parsed.success && evidence.answered &&
        ["HIGH","MEDIUM"].includes(evidence.confidence) && evidence.citations.length &&
        (evidence.model_used === "OFFLINE MOCK MODE") === config.OFFLINE_MOCK_MODE &&
        !unsafeContent(evidence.question) && !warnings.has("KB_OFFLINE")) {
      try {
        // Revalidate the stored tool result against Task 1, including removal and changed chunks.
        const search = await client.search(evidence.question);
        if (search.query !== evidence.question) throw new Review("KB_INVALID_RESPONSE");
        for (const source of evidence.citations) {
          const hit = search.hits.find(h => h.chunk_id === source.chunk_id && h.article_id === source.article_id &&
            h.url === source.url && h.content.startsWith(source.snippet));
          if (!hit) continue;
          const found = passage(requirement, evidence, source, hit.content);
          if (found) { citations.push(found); break; }
        }
      } catch (error) {
        warnings.add(error instanceof Review && error.message !== "KB_UNAVAILABLE" ? error.message : "KB_OFFLINE");
      }
    }
    if (!citations.some(c => c.requirement === requirement)) unanswered.push(requirement);
  }
  if (unanswered.length) warnings.add("KB_GAP");
  return { citations, unanswered };
}
