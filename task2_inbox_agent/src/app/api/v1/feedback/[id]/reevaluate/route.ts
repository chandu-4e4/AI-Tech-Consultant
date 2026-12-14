import { failure, ok } from "@/lib/emailApi";
import { reviewJson } from "@/lib/reviewApi";
import { emailId } from "@/schemas/ingestion";
import { validate } from "@/services/ingestion";
import { reevaluate } from "@/services/review";

export async function POST(request:Request, { params }:{params:Promise<{id:string}>}) {
  try {
    const id=validate(emailId,(await params).id);
    return ok(await reevaluate(id,await reviewJson(request)),"Offline re-evaluation finished.");
  } catch(error) { return failure(error); }
}
