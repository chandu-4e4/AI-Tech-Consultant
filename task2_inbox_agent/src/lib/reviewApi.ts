import { readBody } from "./emailApi";
import { decode, InputError, jsonValue } from "@/services/ingestion";

export async function reviewJson(request: Request) {
  if (request.headers.get("content-type")?.split(";")[0] !== "application/json" || new URL(request.url).search) {
    throw new InputError("Expected a JSON request without query parameters.");
  }
  return jsonValue(decode(await readBody(request, 48000)));
}
