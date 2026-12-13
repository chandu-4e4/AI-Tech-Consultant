import { expect, test } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import Knowledge, { display } from "@/components/Knowledge";
import TriagePanel from "@/components/TriagePanel";
import type { Evidence, TriageResult } from "@/schemas/triage";
import { offlineTriage } from "@/services/offlineTriage";

const evidence: Evidence = {
  question: "Synthetic question", answer: "## Guide\n**Open** [Settings](javascript:alert(1))",
  confidence: "HIGH", answered: true, tool: "lookup_knowledge_base", model_used: "fixture", prompt_version: "v1",
  citations: ["javascript:alert(1)", "data:text/html,bad", "https://user@example.invalid", "https://example.invalid/guide"].map(url => ({
    chunk_id: url, article_id: null, source_kind: "ARTICLE_TEXT", title: "Guide", url,
    category: "Test", folder: "Test", image_urls: [], image_captions: [],
    snippet: "# Details\n- Open settings\nhttps://example.invalid/embedded\n<img src=x onerror=alert(1)><script>bad()</script>",
  })),
};

test("safe text formatting and a single verified source link", () => {
  const html = renderToStaticMarkup(createElement(Knowledge, { evidence }));
  expect(html).toContain("<h4>Guide</h4>");
  expect(html).toContain("Open Settings");
  expect(html).toContain("Source excerpt");
  expect(html.match(/href=/g)).toHaveLength(1);
  expect(html).toContain('href="https://example.invalid/guide"');
  expect(html).not.toMatch(/<script|<img|javascript:|onerror|data:text|embedded|##|\*\*/i);
});

test("historical classification shows derived risk explanations without changing saved data", () => {
  const raw = "Urgent complaint\nI paid twice. Refund the duplicate charge!";
  const result: TriageResult = { classification: offlineTriage(raw), knowledge: null, mode: "OFFLINE MOCK MODE",
    processed_at: "", calls: [], review_reason: "LOW_CONFIDENCE" };
  const snapshot = JSON.stringify(result);
  const markup = renderToStaticMarkup(createElement(TriagePanel, { result, raw }));
  expect(markup).toContain("Possible duplicate charge");
  expect(markup).toContain("confidence is low");
  expect(JSON.stringify(result)).toBe(snapshot);
  expect(["NEEDS_HUMAN_INPUT","how_to","follow_up","HIGH","ANGRY"].map(display))
    .toEqual(["Needs human input","How-to","Follow-up","High","Angry"]);
});

test("historical mock previews are not displayed as complete answers", () => {
  const raw = "Settings\nHow do I open settings and which fields are mandatory?";
  const result: TriageResult = { classification: offlineTriage(raw),
    knowledge: { ...evidence, model_used: "OFFLINE MOCK MODE", answer: "Truncated mock overview" },
    mode: "OFFLINE MOCK MODE", processed_at: "", calls: [], review_reason: null };
  const markup = renderToStaticMarkup(createElement(TriagePanel, { result, raw }));
  expect(markup).not.toContain("Truncated mock overview");
  expect(markup).toContain("Source excerpt");
  expect(markup).toContain("which fields are mandatory");
  expect(markup).toContain("Saved status unchanged");
});
