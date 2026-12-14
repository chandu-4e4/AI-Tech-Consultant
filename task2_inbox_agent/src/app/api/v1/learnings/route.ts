import { z } from "zod";
import { category } from "@/schemas/inbox";
import { validate } from "@/services/ingestion";
import { failure, ok } from "@/lib/emailApi";
import { listMemories } from "@/services/learning";
export function GET(request: Request) {
  try {
    const params = validate(z.strictObject({category:category.optional()}),Object.fromEntries(new URL(request.url).searchParams));
    return ok(listMemories(undefined,params.category),"Learning records.");
  } catch (error) { return failure(error); }
}
