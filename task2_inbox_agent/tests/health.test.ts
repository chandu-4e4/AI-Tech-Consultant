import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { GET } from "@/app/api/v1/health/route";
import { inbox, openInbox, type InboxDb } from "@/db";

vi.mock("@/db", async importOriginal => ({
  ...await importOriginal<typeof import("@/db")>(), inbox: vi.fn(),
}));
let db: InboxDb;
const request = vi.fn<typeof fetch>();
beforeEach(() => {
  db = openInbox(":memory:");
  vi.mocked(inbox).mockReturnValue(db);
  vi.stubEnv("TASK1_BASE_URL", "http://localhost:8001");
  vi.stubEnv("OFFLINE_MOCK_MODE", "true");
  vi.stubEnv("ANTHROPIC_API_KEY", "test-only-placeholder");
  vi.stubGlobal("fetch", request.mockReset());
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  db.$client.close();
});

test("healthy route uses the HTTP contract and never returns credentials", async () => {
  request.mockResolvedValue(Response.json({ success: true, data: {
    service: "task1_knowledge_brain", status: "healthy", active_articles: 7,
  } }));
  const response = await GET();
  expect(response.status).toBe(200);
  const result = await response.json();
  expect(result).toMatchObject({ success: true, error: null, data: { status: "healthy",
    offline_mock_mode: true, knowledge_brain: { online: true, articles: 7 } } });
  expect(JSON.stringify(result)).not.toContain("test-only-placeholder");
  expect(request).toHaveBeenCalledWith("http://localhost:8001/api/v1/health", expect.any(Object));
});

test("network failure retries twice, then leaves the mailbox available", async () => {
  request.mockRejectedValue(new Error("unreachable"));
  const response = await GET();
  expect(response.status).toBe(200);
  expect(request).toHaveBeenCalledTimes(3);
  expect(await response.json()).toMatchObject({ data: { status: "degraded", warning: "KB_UNAVAILABLE" } });
});

test("an unrelated HTTP 200 response does not indicate a healthy brain", async () => {
  request.mockResolvedValue(Response.json({ success: true, data: {} }));
  expect((await (await GET()).json()).data.status).toBe("degraded");
});

test("local database failure returns a sanitized 503", async () => {
  vi.mocked(inbox).mockImplementationOnce(() => { throw new Error("private path"); });
  const response = await GET();
  expect(response.status).toBe(503);
  expect(await response.text()).not.toContain("private path");
  expect(request).not.toHaveBeenCalled();
});
