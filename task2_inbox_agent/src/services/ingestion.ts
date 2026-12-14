import { createHash } from "node:crypto";
import { parse } from "csv-parse/sync";
import { z } from "zod";
import type { InboxDb } from "@/db";
import { eq,desc } from "drizzle-orm";
import { reset } from "./autonomy";
import { emails } from "@/db/schema";
import { columns, incoming, maxBytes, maxRows, recordList, type Incoming, type ImportResult } from "@/schemas/ingestion";

export class InputError extends Error {
  constructor(message: string, readonly status = 400) { super(message); }
}

export function decode(bytes: Uint8Array): string {
  if (bytes.byteLength > maxBytes) throw new InputError("File exceeds 2 MiB.", 413);
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    throw new InputError("Use a UTF-8 encoded file.");
  }
}

export function jsonValue(text: string): unknown {
  try { return JSON.parse(text); }
  catch { throw new InputError("Invalid JSON syntax."); }
}

export function records(text: string, format: "json" | "csv"): unknown[] {
  if (Buffer.byteLength(text) > maxBytes) throw new InputError("File exceeds 2 MiB.", 413);
  let value: unknown;
  if (format === "json") {
    value = jsonValue(text);
  } else {
    let lines: string[][];
    try {
      lines = parse(text, {
        bom: true, skip_empty_lines: true, relax_column_count: true,
        to: maxRows + 2,
      });
    } catch {
      throw new InputError("Malformed CSV. Check commas and quoted fields.");
    }
    const header = lines.shift()?.map(key => key.trim());
    if (!header || header.length !== columns.length || !columns.every(key => header.includes(key))) {
      throw new InputError("Use the five column names in the CSV template, each exactly once.");
    }
    value = lines.map(row => row.length === header.length
      ? Object.fromEntries(header.map((key, index) => [key, row[index]]))
      : null);
  }
  const list = recordList.safeParse(value);
  if (!list.success) throw new InputError("Supply an array or CSV with 1 to 500 records.");
  return list.data;
}

function identity(item: Incoming): string {
  // Exclude the display name. A sender may change their name across exports.
  const identityFields = [item.sender_email, item.subject.normalize("NFC"),
    item.body.trim().normalize("NFC"), item.received_at];
  return "EML-" + createHash("sha256").update(JSON.stringify(identityFields)).digest("hex");
}

export function ingest(db: InboxDb, items: unknown[]): ImportResult {
  const result: ImportResult = { imported: 0, duplicates: 0, invalid: 0, issues: [] };
  const valid: { item: Incoming; row: number }[] = [];
  items.forEach((raw, index) => {
    const parsed = incoming.safeParse(raw);
    const row = index + 1;
    if (parsed.success) valid.push({ item: parsed.data, row });
    else {
      const fields = new Set(parsed.error.issues.map(issue => issue.path[0] ?? "record structure"));
      result.invalid++;
      result.issues.push({ row, message: "Check " + [...fields].join(", ") });
    }
  });
  db.transaction(tx => {
    for (const { item, row } of valid) {
      const id = identity(item);
      const inserted = tx.insert(emails).values({
        id, threadId: id, senderName: item.sender_name, senderEmail: item.sender_email,
        subject: item.subject, body: item.body, receivedAt: item.received_at, status: "RECEIVED",
      }).onConflictDoNothing({ target: emails.id }).run();
      if (items.length === 1) result.id = id;
      if (inserted.changes) {
        result.imported++;
        if (/^\s*re:|\b(reopen|unresolved|still not|dissatisfied|didn't work)\b/i.test(item.subject+" "+item.body)) {
          const topic=(s:string)=>s.replace(/^(\s*re:\s*)+/i,"").trim().toLowerCase();
          const prior=tx.select().from(emails).where(eq(emails.senderEmail,item.sender_email))
            .orderBy(desc(emails.receivedAt)).all().find(r=>r.status.includes("SENT") && r.receivedAt<item.received_at && topic(r.subject)===topic(item.subject));
          if(prior?.category){
            tx.update(emails).set({threadId:prior.threadId}).where(eq(emails.id,id)).run();
            reset(tx,prior.category,"Thread reopened / "+id);
          }
        }
      }
      else {
        result.duplicates++;
        result.issues.push({ row, message: "Already in mailbox" });
      }
    }
  });
  result.issues.sort((a,b) => a.row - b.row);
  return result;
}

export function validate<T>(schema: z.ZodType<T>, value: unknown): T {
  const result = schema.safeParse(value);
  if (!result.success) throw new InputError("Invalid " + (result.error.issues[0]?.path.join(".") || "input"));
  return result.data;
}
