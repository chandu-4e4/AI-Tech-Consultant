import { failure, ok } from "@/lib/emailApi";
import { emailId } from "@/schemas/ingestion";
import { InputError, validate } from "@/services/ingestion";
import { emailById } from "@/services/mailbox";

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  try {
    const email = emailById(validate(emailId, (await params).id));
    if (!email) throw new InputError("Email not found.", 404);
    return ok(email, "Email retrieved.");
  } catch (error) { return failure(error); }
}
