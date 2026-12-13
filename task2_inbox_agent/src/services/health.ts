import { sql } from "drizzle-orm";
import { inbox } from "@/db";
import { settings } from "@/lib/config";
import { checkBrain } from "@/lib/kbClient";

export async function healthReport() {
  try {
    const config = settings();
    inbox().get(sql`SELECT id FROM emails LIMIT 1`);
    const brain = await checkBrain(config.TASK1_BASE_URL);
    return {
      success: true,
      message: brain.online ? "Inbox and Knowledge Brain are available." : "Inbox available. Knowledge Brain unavailable.",
      data: {
        service: "task2_inbox_agent",
        status: brain.online ? "healthy" : "degraded",
        database: "ready",
        offline_mock_mode: config.OFFLINE_MOCK_MODE,
        knowledge_brain: brain,
        warning: brain.online ? null : "KB_UNAVAILABLE",
      },
      error: null,
    } as const;
  } catch {
    return {
      success: false, message: "Inbox unavailable.", data: null,
      error: { code: "INTERNAL_ERROR", details: "Check server configuration and SQLite availability." },
    } as const;
  }
}
