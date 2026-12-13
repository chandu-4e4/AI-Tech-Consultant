import { healthReport } from "@/services/health";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(): Promise<Response> {
  const report = await healthReport();
  return Response.json(report, {
    status: report.success ? 200 : 503,
    headers: { "Cache-Control": "no-store" },
  });
}
