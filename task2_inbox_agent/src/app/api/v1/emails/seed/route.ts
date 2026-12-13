import { open } from "node:fs/promises";
import { join } from "node:path";
import { inbox } from "@/db";
import { checkOrigin, failure, ok } from "@/lib/emailApi";
import { maxBytes } from "@/schemas/ingestion";
import { decode, ingest, InputError, records } from "@/services/ingestion";

export async function POST(request: Request) {
  try {
    checkOrigin(request);
    const handle = await open(join(process.cwd(), "data", "seed_emails.json"), "r");
    try {
      if ((await handle.stat()).size > maxBytes) throw new InputError("Seed file exceeds 2 MiB.", 413);
      const rows = records(decode(await handle.readFile()), "json");
      return ok(ingest(inbox(), rows), "Seed file processed.");
    } finally { await handle.close(); }
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      return failure(new InputError("No data/seed_emails.json file found.", 404));
    }
    return failure(error);
  }
}
