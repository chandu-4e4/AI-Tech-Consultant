import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync, copyFileSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import Database from "better-sqlite3";
import { drizzle } from "drizzle-orm/better-sqlite3";
import { migrate } from "drizzle-orm/better-sqlite3/migrator";
import { expect, test } from "vitest";
import { openInbox } from "@/db";
import { emails, emailTriage, llmTelemetry } from "@/db/schema";

test("Phase 3.2 migration preserves synthetic received mail and historical telemetry", () => {
  const dir = mkdtempSync(join(tmpdir(), "triage-migration-"));
  const path = join(dir, "fixture.db");
  try {
    const journal = JSON.parse(readFileSync("drizzle/meta/_journal.json", "utf8"));
    mkdirSync(join(dir, "meta"));
    writeFileSync(join(dir, "meta/_journal.json"), JSON.stringify({ ...journal, entries: journal.entries.slice(0,1) }));
    copyFileSync("drizzle/0000_hot_domino.sql", join(dir, "0000_hot_domino.sql"));
    const old = new Database(path);
    try {
      migrate(drizzle(old), { migrationsFolder: dir });
      old.exec(`
        INSERT INTO emails(id,thread_id,sender_name,sender_email,subject,body)
        VALUES ('synthetic','thread','Synthetic','unit@example.invalid','Test','Preserve this');
        INSERT INTO llm_telemetry(id,operation,model,prompt_id,prompt_version,latency_ms,success,execution_mode)
        VALUES ('old','test','unit','fixture','v1',0,1,'OFFLINE MOCK MODE')
      `);
    } finally { old.close(); }
    const db = openInbox(path);
    try {
      expect(db.select().from(emails).get()).toMatchObject({ body: "Preserve this", status: "RECEIVED" });
      expect(db.select().from(llmTelemetry).get()?.costBasis).toBe("UNVERIFIED");
      expect(db.select().from(emailTriage).all()).toEqual([]);
    } finally { db.$client.close(); }
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
