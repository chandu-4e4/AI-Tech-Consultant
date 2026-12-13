import { inbox } from "@/db";
import { failure, ok, readBody } from "@/lib/emailApi";
import { listQuery } from "@/schemas/ingestion";
import { decode, ingest, InputError, jsonValue, validate } from "@/services/ingestion";
import { mailbox } from "@/services/mailbox";

export async function GET(request: Request) {
  try {
    const query = validate(listQuery, Object.fromEntries(new URL(request.url).searchParams));
    return ok(mailbox(query), "Mailbox retrieved.");
  } catch (error) { return failure(error); }
}

export async function POST(request: Request) {
  try {
    if (request.headers.get("content-type")?.split(";")[0] !== "application/json") {
      throw new InputError("Use application/json.");
    }
    const item = jsonValue(decode(await readBody(request, 320 * 1024)));
    const result = ingest(inbox(), [item]);
    if (result.invalid) throw new InputError(result.issues[0]?.message ?? "Invalid email.");
    return result.imported ? ok(result, "Email received.", 201) : ok(result, "Email already exists.");
  } catch (error) { return failure(error); }
}
