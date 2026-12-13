import { z } from "zod";

const health = z.object({
  success: z.literal(true),
  data: z.object({
    service: z.literal("task1_knowledge_brain"),
    status: z.literal("healthy"),
    active_articles: z.number().int().nonnegative(),
  }),
});

export async function checkBrain(base: string, request: typeof fetch = fetch) {
  // Keep the health probe within the launcher's two-second polling budget.
  const deadline = AbortSignal.timeout(1500);
  for (let attempt = 0; attempt < 3 && !deadline.aborted; attempt++) {
    try {
      const response = await request(base + "/api/v1/health", {
        cache: "no-store", signal: deadline, redirect: "error",
      });
      if (response.ok) {
        const result = health.safeParse(await response.json());
        if (result.success) return { online: true, articles: result.data.data.active_articles } as const;
        break;
      }
      if (response.status < 500) break;
    } catch {
      if (deadline.aborted) break;
    }
    if (attempt < 2) await new Promise(resolve => setTimeout(resolve, 50 * (attempt + 1)));
  }
  return { online: false, articles: null } as const;
}
