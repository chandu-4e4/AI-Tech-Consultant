import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { eq } from "drizzle-orm";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { inbox, openInbox, type InboxDb } from "@/db";
import { emails } from "@/db/schema";
import { GET, POST } from "@/app/api/v1/emails/route";
import { POST as upload } from "@/app/api/v1/emails/import/route";
import { GET as detail } from "@/app/api/v1/emails/[id]/route";
import MailList from "@/components/MailList";
import { listQuery, maxBytes } from "@/schemas/ingestion";
import { mailbox } from "@/services/mailbox";

vi.mock("@/db", async importOriginal => ({
  ...await importOriginal<typeof import("@/db")>(), inbox: vi.fn(),
}));

// Synthetic fixture for isolated tests only. Never use the application's inbox.
const synthetic = {
  sender_name: "Synthetic Test", sender_email: "unit@example.invalid",
  subject: "Synthetic, test", body: "Line one\nLine two",
  received_at: "2026-12-13T09:30:00+05:30",
};
const url = "http://localhost:3002/api/v1/emails";
let dir: string;
let db: InboxDb;
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "inbox-test-"));
  db = openInbox(join(dir, "isolated.db"));
  vi.mocked(inbox).mockImplementation(() => db);
});
afterEach(() => {
  db.$client.close();
  rmSync(dir, { recursive: true, force: true });
});
function manual(value: unknown) {
  return POST(new Request(url, { method: "POST", body: JSON.stringify(value),
    headers: { "Content-Type": "application/json" } }));
}
function file(name: string, data: string | Uint8Array<ArrayBuffer>) {
  const form = new FormData();
  form.append("file", new File([data], name));
  return upload(new Request(url + "/import", { method: "POST", body: form }));
}
async function list(query = "") {
  const response = await GET(new Request(url + query));
  return (await response.json()).data;
}

test("manual entry is RECEIVED and survives reopening the SQLite file", async () => {
  const response = await manual(synthetic);
  expect(response.status).toBe(201);
  const { data } = await response.json();
  db.$client.close();
  db = openInbox(join(dir, "isolated.db"));
  const get = await detail(new Request(url + "/" + data.id), { params: Promise.resolve({ id: data.id }) });
  expect((await get.json()).data).toMatchObject({
    ...synthetic, received_at: "2026-12-13T04:00:00.000Z", status: "RECEIVED", category: null,
  });
  const again = await manual({ ...synthetic, sender_email: "UNIT@example.invalid", body: "Line one\r\nLine two",
    received_at: "2026-12-13T04:00:00Z" });
  expect((await again.json()).data).toMatchObject({ imported: 0, duplicates: 1, id: data.id });
  expect((await list()).total).toBe(1);
});

test("JSON mixed rows count in-file and replay duplicates; new receipt times are distinct", async () => {
  const payload = JSON.stringify([synthetic, synthetic, { ...synthetic, subject: " " },
    { ...synthetic, received_at: "2026-12-14T04:00:00Z" }]);
  const first = await file("inbox.json", payload);
  expect((await first.json()).data).toMatchObject({
    imported: 2, duplicates: 1, invalid: 1, issues: [{row: 2}, {row: 3}],
  });
  expect((await (await file("again.json", payload)).json()).data).toMatchObject({
    imported: 0, duplicates: 3, invalid: 1,
  });
});

test("CSV accepts BOM, reordered headers, quoted commas, escaped quotes and multiline UTF-8", async () => {
  await manual(synthetic);
  const text = '\uFEFFsubject,body,sender_name,sender_email,received_at\r\n' +
    '"Synthetic, test","Line one\r\nLine two",Synthetic,unit@example.invalid,2026-12-13T04:00:00Z\r\n' +
    '"Synthetic ""two""","café · ₹\nこんにちは",Synthetic,unit@example.invalid,2026-12-13T04:00:00Z\r\n' +
    'missing,fields';
  const response = await file("inbox.csv", text);
  expect((await response.json()).data).toMatchObject({ imported: 1, duplicates: 1, invalid: 1 });
  const result = await list("?q=caf");
  expect(result.rows[0]).toMatchObject({ subject: 'Synthetic "two"', preview: "café · ₹\nこんにちは" });
});

test.each([{ sender_name: "" }, { sender_email: "bad" }, { body: "  " }, { subject: "a\nb" },
  { received_at: "2026-02-30T01:20:00Z" }, { status: "AUTO_SENT" }, { body: "x".repeat(50001) }])(
  "manual validation rejects invalid fields and status overrides", async fields => {
    const response = await manual({ ...synthetic, ...fields });
    expect(response.status).toBe(400);
    expect((await response.json()).error.code).toBe("INVALID_INPUT");
    expect((await list()).total).toBe(0);
  });

test("rejects malformed, oversized and unsupported files before inserting", async () => {
  for (const [name, data] of [
    ["x.json", "{"], ["x.csv", "a,b\n1,2"], ["x.csv", 'sender_name,sender_email,subject,body,received_at\n"bad'],
    ["x.txt", "[]"], ["x.json", JSON.stringify(Array(501).fill(synthetic))],
    ["x.csv", "sender_name,sender_email,subject,body,received_at\n" + "x,x,x,x,x\n".repeat(501)],
    ["x.json", new Uint8Array([255, 254, 255])],
  ] as const) expect((await file(name, data)).status).toBe(400);
  expect((await file("x.json", "a".repeat(maxBytes + 20000))).status).toBe(413);
  expect((await list()).total).toBe(0);
});

test("search, exact filters, queue totals and stable pages with matching timestamps", async () => {
  const items = ["Alpha", "Beta", "Gamma", "100%"].map(subject => ({ ...synthetic, subject }));
  await file("synthetic.json", JSON.stringify(items));
  db.update(emails).set({ category: "quote", urgency: "HIGH", status: "NEEDS_HUMAN_INPUT" })
    .where(eq(emails.subject, "Alpha")).run();
  db.update(emails).set({ status: "CLOSED" }).where(eq(emails.subject, "Beta")).run();
  const filtered = await list("?category=quote&urgency=HIGH&status=NEEDS_HUMAN_INPUT");
  expect(filtered.total).toBe(1);
  expect(filtered.rows[0].subject).toBe("Alpha");
  expect(filtered.totals).toMatchObject({ inbox: 3, review: 1, closed: 1, drafts: 0 });
  expect((await list("?view=review")).total).toBe(1);
  expect((await list("?q=%25")).total).toBe(1);
  expect((await list("?q=LINE%20TWO")).total).toBe(4);
  expect((await list("?q=unit%40example")).total).toBe(4);
  const a = await list("?page=1&limit=2");
  const b = await list("?page=2&limit=2");
  expect(a.pages).toBe(2);
  expect(new Set([...a.rows, ...b.rows].map(row => row.id)).size).toBe(4);
  expect((await GET(new Request(url + "?page=-1"))).status).toBe(400);
  expect((await GET(new Request(url + "?status=OTHER"))).status).toBe(400);
});

test("message listing and detail escape untrusted markup", async () => {
  const html = "<script>alert(1)</script>";
  const { data } = await (await manual({ ...synthetic, body: html, subject: html })).json();
  const query = listQuery.parse({});
  for (const selected of [undefined, data.id]) {
    const markup = renderToStaticMarkup(<MailList query={query} label="Inbox" data={mailbox(query)} selected={selected}/>);
    expect(markup).not.toContain(html);
    expect(markup).toContain("&lt;script&gt;");
  }
  expect((await detail(new Request(url + "/missing"), { params: Promise.resolve({id:"missing"}) })).status).toBe(404);
});
