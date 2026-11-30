import { resolve } from "node:path";
import { defineConfig } from "./runtime.mjs";

export default defineConfig({
  testDir: resolve("e2e"),
  testMatch:
    process.env.E2E_R3_MAINLINE_ONLY === "1"
      ? "**/r4a1-mainline.spec.mjs"
      : [
          "**/r4-*.spec.mjs",
          "**/r3-*.spec.mjs",
          "**/r4a1-*.spec.mjs",
          "**/r4a2-*.spec.mjs",
          "**/r4b-*.spec.mjs",
          "**/r5-*.spec.mjs",
          "**/r6-*.spec.mjs",
          "**/r7-*.spec.mjs",
          "**/r8-*.spec.mjs",
          "**/r9-*.spec.mjs",
          "**/r10-*.spec.mjs",
          "**/r11-*.spec.mjs",
          "**/r12-*.spec.mjs",
        ],
  workers: 1,
  retries: 0,
  timeout: 600_000,
  expect: { timeout: 10_000 },
  outputDir: resolve(process.env.E2E_EVIDENCE_DIR, "test-results"),
  reporter: [["list"]],
  use: {
    actionTimeout: 30_000,
    baseURL: process.env.E2E_BASE_URL,
    viewport: { width: 1366, height: 768 },
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    reducedMotion: "reduce",
    trace: "off",
    screenshot: "off",
    launchOptions: process.env.E2E_CHROMIUM
      ? { executablePath: process.env.E2E_CHROMIUM }
      : {},
  },
});
