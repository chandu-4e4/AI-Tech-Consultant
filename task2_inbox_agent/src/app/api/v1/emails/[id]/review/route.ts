import { failure, ok } from "@/lib/emailApi";
import { reviewJson } from "@/lib/reviewApi";
import { emailId } from "@/schemas/ingestion";
import { InputError, validate } from "@/services/ingestion";
import { extractionFor, review, reviewFor } from "@/services/review";

type Context = { params: Promise<{ id: string }> };
export async function POST(request: Request, { params }: Context) {
  try {
    const data = await review(validate(emailId,(await params).id), await reviewJson(request));
    return ok(data, "Feedback saved. No delivery requested.",201);
  } catch (error) { return failure(error); }
}
export async function GET(_: Request, { params }: Context) {
  try {
    const data = reviewFor(validate(emailId,(await params).id));
    if (!data) throw new InputError("No review found.",404);
    return ok({...data,extraction:extractionFor(data)},"Review retrieved.");
  } catch (error) { return failure(error); }
}
