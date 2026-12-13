import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { parseEnv } from "node:util";
import { z } from "zod";

const baseUrl = z.url({ protocol: /^https?$/ }).refine(value => {
  const url = new URL(value);
  return !url.username && !url.password && !url.search && !url.hash;
}).transform(value => value.replace(/\/+$/, ""));

export const environment = z.object({
  TASK1_BASE_URL: baseUrl.default("http://localhost:8001"),
  TASK2_BASE_URL: baseUrl.default("http://localhost:3002"),
  CLAUDE_FAST_MODEL: z.string().trim().min(1).default("claude-haiku-4-5"),
  CLAUDE_BALANCED_MODEL: z.string().trim().min(1).default("claude-sonnet-4-5"),
  ANTHROPIC_API_KEY: z.string().trim().optional(),
  OFFLINE_MOCK_MODE: z.enum(["true", "false"]).default("false").transform(value => value === "true"),
  USD_TO_INR: z.coerce.number().positive().default(85),
});
export type Settings = z.output<typeof environment>;

// Server modules only. Keep credentials out of client props and response payloads.
export function settings(): Settings {
  let local: Record<string, string | undefined> = {};
  try {
    local = parseEnv(readFileSync(resolve(process.cwd(), "..", ".env"), "utf8"));
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  return environment.parse({ ...local, ...process.env });
}
