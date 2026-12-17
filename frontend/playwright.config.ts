import { defineConfig } from "@playwright/test";
const baseURL = "http://127.0.0.1:8897";
export default defineConfig({
  testDir: "tests",
  workers: 1,
  use: {
    baseURL,
    channel: process.env.METEOR_TEST_BROWSER,
    launchOptions: { args: ["--enable-unsafe-swiftshader"] },
  },
  webServer: {
    cwd: "..",
    command: "uv run --locked python tests/browser_station.py",
    url: baseURL + "/api/station",
    reuseExistingServer: false,
    timeout: 60000,
  },
});
