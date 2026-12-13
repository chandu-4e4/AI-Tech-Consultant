import { inbox } from "@/db";
import { failure, ok, uploadedRows } from "@/lib/emailApi";
import { ingest } from "@/services/ingestion";

export async function POST(request: Request) {
  try {
    const rows = await uploadedRows(request);
    return ok(ingest(inbox(), rows), "Import processed.");
  } catch (error) { return failure(error); }
}
