import { expect, test } from "vitest";
import { environment } from "@/lib/config";

test("local defaults work without an API key", () => {
  expect(environment.parse({})).toMatchObject({
    TASK1_BASE_URL: "http://localhost:8001", TASK2_BASE_URL: "http://localhost:3002",
    OFFLINE_MOCK_MODE: false, USD_TO_INR: 85,
  });
});

test("model names, URLs and offline mode are configurable", () => {
  expect(environment.parse({ TASK1_BASE_URL: "http://localhost:8001/", OFFLINE_MOCK_MODE: "true",
    CLAUDE_FAST_MODEL: "fast", CLAUDE_BALANCED_MODEL: "balanced" })).toMatchObject({
    OFFLINE_MOCK_MODE: true, TASK1_BASE_URL: "http://localhost:8001", CLAUDE_FAST_MODEL: "fast",
    CLAUDE_BALANCED_MODEL: "balanced",
  });
  expect(environment.parse({ OFFLINE_MOCK_MODE: "false" }).OFFLINE_MOCK_MODE).toBe(false);
});

test.each([{ TASK1_BASE_URL: "file:///tmp/test" }, { TASK1_BASE_URL: "https://a:b@example.org" },
  { OFFLINE_MOCK_MODE: "maybe" }, { USD_TO_INR: "-1" }])("invalid environment is rejected", input => {
  expect(environment.safeParse(input).success).toBe(false);
});
