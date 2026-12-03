import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

const defaultDatabasePath = resolve(process.cwd(), ".healthy-test.db");
const databaseUrl =
  process.env.HEALTHY_DATABASE_URL ??
  `sqlite+pysqlite:///${defaultDatabasePath}`;

export default defineConfig({
  testDir: ".",
  outputDir: process.env.HEALTHY_PLAYWRIGHT_OUTPUT_DIR ?? "test-results",
  testMatch: [
    "identity.spec.ts",
    "account_summary.spec.ts",
    "health_metrics.spec.ts",
    "symptom_logs.spec.ts",
    "health_actions.spec.ts",
    "health_assistant_today.spec.ts",
    "health_reports.spec.ts",
    "health_report_intakes.spec.ts",
    "report_intake_retry.spec.ts",
    "health_history.spec.ts",
    "health_analytics.spec.ts",
    "height_profile.spec.ts",
  ],

  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: "line",
  use: {
    baseURL: "http://127.0.0.1:3000",
    browserName: "chromium",
    channel: process.env.HEALTHY_BROWSER_CHANNEL === "chrome" ? "chrome" : undefined,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command:
        "uv run --extra report-ocr --extra legacy-postgres --directory apps/api python -m uvicorn healthy.main:app --host 127.0.0.1 --port 8000",
      cwd: process.cwd(),
      url: "http://127.0.0.1:8000/v1/session",
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        HEALTHY_ENV: "test",
        HEALTHY_DATABASE_URL: databaseUrl,
        HEALTHY_COOKIE_SECURE: "false",
        HEALTHY_ALLOWED_ORIGINS: "http://127.0.0.1:3000",
        HEALTHY_EMAIL_NOTIFICATIONS_ENABLED: "true",
        HEALTHY_SMTP_HOST: "smtp.invalid",
        HEALTHY_SMTP_FROM_ADDRESS: "no-reply@healthy.invalid",
        HEALTHY_SMTP_STARTTLS: "true",
        ...(process.env.HEALTHY_OCR_TESSDATA_DIR
          ? { HEALTHY_OCR_TESSDATA_DIR: process.env.HEALTHY_OCR_TESSDATA_DIR }
          : {}),
      },
    },
    {
      command: "npm run start --workspace @healthy/web",
      cwd: process.cwd(),
      url: "http://127.0.0.1:3000",
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        HEALTHY_API_ORIGIN: "http://127.0.0.1:8000",
      },
    },
  ],
});
