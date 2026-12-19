import { defineConfig } from "@playwright/test";

const WEB = 3131;
const MOCK = 8098;
// The website signs the person's address as it would behind an AWS load balancer (D-231); the stand-in API checks it with the
// same key. Not a secret: a test value, the same letter repeated.
const env = {
  API_URL: `http://localhost:${MOCK}`,
  NEXT_PUBLIC_API_URL: `http://localhost:${MOCK}`,
  NEXT_DIST_DIR: ".next-e2e",
  PORT: String(MOCK),
  CLIENT_IP_SOURCE: "edge-appended",
  CLIENT_IP_KEYS: "a".repeat(40),
};

// Runs against the website built for production plus a stand-in for the backend's login endpoints (e2e/mock-api.mjs).
// Uses the Chrome already installed on the machine, so no browser is downloaded.
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  // No reruns: a test that fails once is a failure (testing.md section 0, Google's flaky-test practice).
  retries: 0,
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${WEB}`, channel: "chrome", trace: "retain-on-failure", extraHTTPHeaders: { "x-forwarded-for": "203.0.113.7" } },
  webServer: [
    { command: "node e2e/mock-api.mjs", url: `http://localhost:${MOCK}/__state`, env, reuseExistingServer: !process.env.CI },
    { command: `pnpm build && pnpm start -p ${WEB}`, url: `http://localhost:${WEB}/sign-in`, env, timeout: 240_000, reuseExistingServer: !process.env.CI },
  ],
});
