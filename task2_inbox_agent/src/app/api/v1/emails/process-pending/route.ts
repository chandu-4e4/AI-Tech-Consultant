import { checkOrigin, failure, ok } from "@/lib/emailApi";
import { processPending } from "@/services/triage";

export async function POST(request: Request) {
  try {
    checkOrigin(request);
    return ok(await processPending(), "Pending batch finished.");
  } catch (error) { return failure(error); }
}
