import { defineConfig, devices } from "@playwright/test";

// Smoke test against a running stack (dev server + API, or the Docker Compose web service).
//   BASE_URL=http://localhost:5173 DEMO_USER_EMAIL=... DEMO_USER_PASSWORD=... npx playwright test
// SCREENSHOTS=1 also writes full-page screenshots to docs/screenshots/m6 (run the API with
// MASK_PROVIDER_NAMES=true for those, so no real names appear).
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:5173",
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
});
