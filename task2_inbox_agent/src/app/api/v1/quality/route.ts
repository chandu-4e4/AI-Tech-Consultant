import { z } from "zod";
import { validate } from "@/services/ingestion";
import { failure, ok } from "@/lib/emailApi";
import { quality } from "@/services/quality";
export function GET(request: Request) {
  try {
    const params = validate(z.strictObject({cutoff:z.iso.datetime().optional()}),Object.fromEntries(new URL(request.url).searchParams));
    return ok(quality(undefined,params.cutoff && new Date(params.cutoff).toISOString()),"Review metrics.");
  } catch (error) { return failure(error); }
}
