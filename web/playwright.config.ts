import { defineConfig } from "@playwright/test";

// Tests the built page as served by the real Python service, not a mock.
export default defineConfig({
  testDir: "e2e",
  use: { baseURL: "http://127.0.0.1:8124", channel: process.env.PW_CHANNEL },
  webServer: {
    command: "python -m inbox migrate && python -m uvicorn inbox.app:from_env --factory --port 8124",
    cwd: "..",
    url: "http://127.0.0.1:8124/ready",
    env: {
      DATABASE_URL: process.env.DATABASE_URL ?? "",
      PLATFORM_SECRET: "end-to-end-test-secret",
      DEMO_MODE: "1",
    },
  },
});
