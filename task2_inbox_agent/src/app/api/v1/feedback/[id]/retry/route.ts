import { z } from "zod";
import { failure, ok } from "@/lib/emailApi";
import { reviewJson } from "@/lib/reviewApi";
import { emailId } from "@/schemas/ingestion";
import { validate } from "@/services/ingestion";
import { retryExtraction } from "@/services/review";

export async function POST(request: Request, { params }: { params: Promise<{id:string}> }) {
  try {
    const id = validate(emailId,(await params).id);
    const { attempt } = validate(z.strictObject({attempt:z.int().positive()}),await reviewJson(request));
    return ok({learning:await retryExtraction(id,attempt)}, "Extraction attempt finished.");
  } catch (error) { return failure(error); }
}
