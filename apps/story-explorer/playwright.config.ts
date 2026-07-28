import { defineConfig, devices } from "@playwright/test";

const chromiumExecutablePath =
  process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const baseURL =
  process.env.STORY_EXPLORER_E2E_BASE_URL ??
  "http://127.0.0.1:4173/";

export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "real-artifacts.spec.ts",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  reporter: "list",
  use: {
    baseURL,
    trace: "retain-on-failure",
  },
  webServer: {
    command: "npm run preview:e2e",
    url: baseURL,
    reuseExistingServer: process.env.CI !== "true",
    timeout: 60_000,
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        launchOptions: chromiumExecutablePath
          ? { executablePath: chromiumExecutablePath }
          : undefined,
      },
    },
  ],
});
