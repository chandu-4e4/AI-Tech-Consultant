import { checkOrigin, failure, ok } from "@/lib/emailApi";
import { emailId } from "@/schemas/ingestion";
import { validate } from "@/services/ingestion";
import { processEmail } from "@/services/triage";

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  try {
    checkOrigin(request);
    const result = await processEmail(validate(emailId, (await params).id));
    return ok(result, result.review_reason ? "Human review required." : "Email triaged.");
  } catch (error) { return failure(error); }
}
