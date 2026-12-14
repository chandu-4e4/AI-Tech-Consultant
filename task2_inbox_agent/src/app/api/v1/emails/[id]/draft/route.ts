import { z } from "zod";
import { checkOrigin, failure, ok, readBody } from "@/lib/emailApi";
import { emailId } from "@/schemas/ingestion";
import { activeDraft, generateDraft } from "@/services/draftService";
import { InputError, validate } from "@/services/ingestion";

type Context = { params: Promise<{ id: string }> };

function parseId(request: Request, id: string) {
  if (new URL(request.url).search) throw new InputError("Unexpected query parameters.");
  return validate(emailId, id);
}

export async function POST(request: Request, { params }: Context) {
  try {
    checkOrigin(request);
    const id = parseId(request, (await params).id);
    if (request.body) {
      const bytes = await readBody(request, 256);
      if (bytes.length) {
        if (request.headers.get("content-type")?.split(";")[0] !== "application/json") {
          throw new InputError("Expected JSON.", 415);
        }
        try { z.strictObject({}).parse(JSON.parse(bytes.toString("utf8"))); }
        catch { throw new InputError("Only an empty JSON object is allowed."); }
      }
    }
    return ok(await generateDraft(id), "Unsent draft saved for review.", 201);
  } catch (error) { return failure(error); }
}

export async function GET(request: Request, { params }: Context) {
  try {
    const result = activeDraft(parseId(request, (await params).id));
    if (!result) throw new InputError("Draft not found.", 404);
    return ok(result, "Unsent draft.");
  } catch (error) { return failure(error); }
}
