import Database from "better-sqlite3";
import { drizzle } from "drizzle-orm/better-sqlite3";
import { migrate } from "drizzle-orm/better-sqlite3/migrator";
import { join } from "node:path";
import { category } from "../schemas/inbox";
import * as schema from "./schema";

export function openInbox(filename: string) {
  const sqlite = new Database(filename);
  try {
    sqlite.pragma("foreign_keys = ON");
    sqlite.pragma("journal_mode = WAL");
    const db = drizzle(sqlite, { schema });
    migrate(db, { migrationsFolder: join(process.cwd(), "drizzle") });
    db.insert(schema.categoryAutonomy)
      .values(category.options.map(category => ({ category })))
      .onConflictDoNothing().run();
    return db;
  } catch (err) {
    sqlite.close();
    throw err;
  }
}

export type InboxDb = ReturnType<typeof openInbox>;
const shared = globalThis as typeof globalThis & { inboxConnection?: InboxDb };
export function inbox(): InboxDb {
  return shared.inboxConnection ??= openInbox(join(process.cwd(), "data", "inbox.db"));
}
