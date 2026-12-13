import { z } from "zod";
import { maxBytes } from "@/schemas/ingestion";
import { decode, InputError, records, validate } from "@/services/ingestion";

export function ok(data: unknown, message: string, status = 200) {
  return Response.json({ success: true, message, data, error: null }, { status });
}

export function failure(error: unknown) {
  const status = error instanceof InputError ? error.status : 500;
  const message = error instanceof InputError ? error.message : "Mailbox operation failed.";
  const code = status === 409 ? "INVALID_STATE_TRANSITION" : status === 500 ? "INTERNAL_ERROR" : status === 404 ? "NOT_FOUND" : "INVALID_INPUT";
  return Response.json({ success: false, message, data: null, error: { code, details: message } }, { status });
}

export function checkOrigin(request: Request) {
  if (request.headers.get("sec-fetch-site") === "cross-site") {
    throw new InputError("Cross-site submissions are disabled.", 403);
  }
  const origin = request.headers.get("origin");
  if (origin && origin !== new URL(request.url).origin && origin !== "http://" + request.headers.get("host")) {
    throw new InputError("Cross-origin submissions are disabled.", 403);
  }
}

// Limit bytes before multipart or JSON parsing, including requests without Content-Length.
export async function readBody(request: Request, limit = maxBytes) {
  checkOrigin(request);
  if (Number(request.headers.get("content-length")) > limit) throw new InputError("Upload too large.", 413);
  const reader = request.body?.getReader();
  if (!reader) throw new InputError("Missing request body.");
  const chunks: Uint8Array[] = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      throw new InputError("Upload too large.", 413);
    }
    chunks.push(value);
  }
  return Buffer.concat(chunks);
}

export async function uploadedRows(request: Request) {
  const type = request.headers.get("content-type") ?? "";
  if (type.startsWith("multipart/form-data")) {
    const bytes = await readBody(request, maxBytes + 16384);
    let form: FormData;
    try {
      form = await new Response(bytes, { headers: { "content-type": type } }).formData();
    } catch {
      throw new InputError("Invalid file upload.");
    }
    const file = validate(z.file().max(maxBytes), form.get("file"));
    if (Array.from(form.keys()).length !== 1 || !/\.(json|csv)$/i.test(file.name)) {
      throw new InputError("Select one JSON or CSV file.");
    }
    return records(decode(new Uint8Array(await file.arrayBuffer())), /\.csv$/i.test(file.name) ? "csv" : "json");
  }
  const format = validate(z.enum(["application/json", "text/csv"]), type.split(";")[0]);
  return records(decode(await readBody(request)), format === "text/csv" ? "csv" : "json");
}
