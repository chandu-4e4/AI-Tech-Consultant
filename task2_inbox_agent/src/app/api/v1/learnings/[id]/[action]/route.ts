import { failure, ok } from "@/lib/emailApi";
import { reviewJson } from "@/lib/reviewApi";
import { emailId } from "@/schemas/ingestion";
import { validate } from "@/services/ingestion";
import { moderate } from "@/services/learning";
import { z } from "zod";

export async function POST(request: Request, { params }: {params:Promise<{id:string;action:string}>}) {
  try {
    const { id, action } = await params;
    return ok(moderate(validate(emailId,id),validate(z.enum(["approve","reject","undo"]),action),
      await reviewJson(request)), "Memory decision saved.");
  } catch (error) { return failure(error); }
}
