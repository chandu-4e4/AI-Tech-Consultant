import { z } from "zod";
import { askData, searchData, type Decision, type Evidence } from "@/schemas/triage";
import { Review } from "./claudeRouter";

type SearchHit = z.infer<typeof searchData>["hits"][number];
type Citation = Evidence["citations"][number];

export function citedHit(source: Citation, hits: SearchHit[]) {
  // The citation schema trims its snippet. Crawl chunks can start with
  // whitespace at an overlap boundary, so compare the normalized prefix.
  return hits.find(hit => hit.chunk_id === source.chunk_id && hit.article_id === source.article_id &&
    hit.url === source.url && hit.title === source.title && hit.source_kind === source.source_kind &&
    hit.content.trimStart().startsWith(source.snippet.trim()));
}

const health = z.object({
  success: z.literal(true),
  data: z.object({
    service: z.literal("task1_knowledge_brain"),
    status: z.literal("healthy"),
    active_articles: z.number().int().nonnegative(),
  }),
});

export async function checkBrain(base: string, request: typeof fetch = fetch) {
  // Keep the health probe within the launcher's two-second polling budget.
  const deadline = AbortSignal.timeout(1500);
  for (let attempt = 0; attempt < 3 && !deadline.aborted; attempt++) {
    try {
      const response = await request(base + "/api/v1/health", {
        cache: "no-store", signal: deadline, redirect: "error",
      });
      if (response.ok) {
        const result = health.safeParse(await response.json());
        if (result.success) return { online: true, articles: result.data.data.active_articles } as const;
        break;
      }
      if (response.status < 500) break;
    } catch {
      if (deadline.aborted) break;
    }
    if (attempt < 2) await new Promise(resolve => setTimeout(resolve, 50 * (attempt + 1)));
  }
  return { online: false, articles: null } as const;
}


export class BrainClient {
  // A query suggestion is never evidence. Only the next validated ask may cite it.
  refinement?: string;
  failureReason?: string;
  constructor(private readonly base: string, private readonly offline: boolean,
    private readonly request: typeof fetch = fetch, private readonly timeout = 10000) {}

  private async call<T>(path: "search" | "ask" | "health", schema: z.ZodType<T>, body?: object): Promise<T> {
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const response = await this.request(this.base + "/api/v1/" + path, {
          method: body ? "POST" : "GET", headers: { "Content-Type": "application/json" },
          body: body && JSON.stringify(body), signal: AbortSignal.timeout(this.timeout),
          cache: "no-store", redirect: "error",
        });
        if (response.ok) {
          const simulated = response.headers.get("X-Model-Mode") === "OFFLINE MOCK MODE";
          if (this.offline !== simulated) throw new Review("KB_MODE_MISMATCH");
          const result = z.object({ success: z.literal(true), data: schema, error: z.null() })
            .safeParse(await response.json());
          if (!result.success) throw new Review("KB_INVALID_RESPONSE");
          return result.data.data;
        }
        if (response.status < 500 && response.status !== 429) throw new Review("KB_UNAVAILABLE");
      } catch (error) {
        if (error instanceof Review) throw error;
        if (error instanceof SyntaxError) throw new Review("KB_INVALID_RESPONSE");
      }
      if (attempt < 2) await new Promise(resolve => setTimeout(resolve, 150 * 2 ** attempt));
    }
    throw new Review("KB_UNAVAILABLE");
  }

  async search(query: string) {
    return this.call("search", searchData, { query, top_k: 5 });
  }

  async ask(question: string) {
    return this.call("ask", askData, {
      question, caller_service: "TASK2_INBOX", top_k: 5, auto_escalate: false,
    });
  }

  async execute({ name, input: { question } }: Decision): Promise<Evidence> {
    this.refinement=undefined;
    this.failureReason=undefined;
    let hits: z.infer<typeof searchData>["hits"] = [];
    // Confirm the server mode before /ask, which can invoke a paid model.
    if (name === "lookup_knowledge_base") {
      const search = await this.search(question);
      if (search.query !== question) throw new Review("KB_INVALID_RESPONSE");
      hits = search.hits;
      if (!search.hits.length) {
        this.failureReason="NO_SEARCH_HITS";
        throw new Review("KB_GAP");
      }
    } else {
      await this.call("health", health.shape.data);
    }
    const response = await this.ask(question);
    if (response.question !== question || (response.model_used === "OFFLINE MOCK MODE") !== this.offline) {
      throw new Review("KB_INVALID_RESPONSE");
    }
    this.failureReason=!response.answered ? "ANSWER_ABSTAINED" : !response.citations.length ? "MISSING_CITATIONS" :
      ["UNKNOWN","LOW"].includes(response.confidence) ? "LOW_EVIDENCE_CONFIDENCE" : undefined;
    if(this.failureReason) throw new Review("KB_GAP");
    if(name==="lookup_knowledge_base" && this.offline && response.citations.some(source=>
        !citedHit(source,hits))){
      this.failureReason="CITATION_MISMATCH";
      throw new Review("KB_GAP");
    }
    if(this.offline){
      const source=response.citations[0]!;
      if(source.article_id) this.refinement=hits
        .filter(h=>h.article_id===source.article_id && h.url===source.url && h.title===source.title)
        .flatMap(h=>[...h.content.matchAll(/^#{2,4}\s+([^\n]{5,140})$/gm)].map(m=>m[1]!.trim()))
        .find(s=>/\b(?:not supported|unavailable|discontinued|no longer available)\b/i.test(s));
    }
    const citations = response.citations.map(source => {
      const match = citedHit(source,hits);
      // Expand only a verified prefix of the same cited chunk returned by Task 1.
      return match ? { ...source, snippet: match.content } : source;
    });
    return { ...response, citations, tool: name };
  }
}
