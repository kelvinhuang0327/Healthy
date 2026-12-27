import { expect, test, type Page } from "@playwright/test";
import { openTab } from "./home";

const password = "Synthetic-Only-Password-42";

async function register(
  page: Page,
  email: string,
  displayName: string,
): Promise<void> {
  await page.goto("/");
  await page.getByTestId("register-form").getByLabel("電子郵件").fill(email);
  await page.getByTestId("register-form").getByLabel("密碼").fill(password);
  await page
    .getByTestId("register-form")
    .getByLabel("你的名稱")
    .fill(displayName);
  await page.getByRole("button", { name: "註冊" }).click();
  await expect(page.getByText("已登入")).toBeVisible();
}

async function post(page: Page, path: string, body?: unknown): Promise<{ id: string }> {
  return page.evaluate(
    async ([requestPath, payload]) => {
      const csrf = document.cookie
        .split("; ")
        .find((cookie) => cookie.startsWith("healthy_csrf="))
        ?.slice("healthy_csrf=".length);
      const response = await fetch(`/api/v1${requestPath}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": decodeURIComponent(csrf ?? ""),
        },
        body: payload,
      });
      if (!response.ok) {
        throw new Error(`${requestPath}: ${response.status} ${await response.text()}`);
      }
      return (await response.json()) as { id: string };
    },
    [path, body === undefined ? undefined : JSON.stringify(body)] as const,
  );
}

function daysAgo(days: number): string {
  return new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();
}

test("Health Analytics shows deterministic summaries for recorded metrics", async ({
  page,
}) => {
  const marker = Date.now();
  await register(page, `analytics-owner-${marker}@example.com`, "Analytics Owner");
  await page.getByTestId("person-card").first().click();

  await openTab(page, "紀錄");
  const metricForm = page.getByTestId("metric-form");
  await metricForm
    .locator('input[name="recorded_at"]')
    .fill(new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString().slice(0, 16));
  await metricForm.locator('input[name="heart_rate_bpm"]').fill("72");
  await metricForm.locator('input[name="weight_kg"]').fill("70");
  await metricForm.getByRole("button", { name: "儲存量測" }).click();
  await expect(page.getByTestId("metric-card")).toHaveCount(1);

  await page.getByTestId("analytics-link").click();
  await expect(page).toHaveURL(/\/analytics\?person_id=/);
  await expect(page.getByRole("heading", { name: "趨勢分析" })).toBeVisible();
  await expect(page.getByTestId("analytics-grid")).toBeVisible();
  await expect(page.getByTestId("analytics-card")).toHaveCount(6);

  const heartRateCard = page.locator(
    '[data-testid="analytics-card"][data-analytics-metric="heart_rate_bpm"]',
  );
  await expect(heartRateCard).toContainText("最新：72 次/分");
  await expect(heartRateCard).not.toContainText("第一筆：");
  await expect(heartRateCard).toContainText("資料太少，看不出趨勢");
  await expect(heartRateCard).toContainText("1 筆資料");
  await expect(heartRateCard).toContainText(
    "這段期間的典型變化：無法計算",
  );
  await expect(heartRateCard).toContainText("每天的典型變化：無法計算");

  await page.getByTestId("analytics-period").selectOption("365");
  await expect(page.getByTestId("analytics-period")).toHaveValue("365");
  await expect(heartRateCard).toContainText("最新：72 次/分");

  await page.getByRole("link", { name: "回到今天" }).click();
  await page.getByTestId("person-card").first().click();
  await openTab(page, "紀錄");
  const nextMetricForm = page.getByTestId("metric-form");
  await nextMetricForm
    .locator('input[name="recorded_at"]')
    .fill(new Date(Date.now() - 12 * 60 * 60 * 1000).toISOString().slice(0, 16));
  await nextMetricForm.locator('input[name="heart_rate_bpm"]').fill("76");
  await nextMetricForm.getByRole("button", { name: "儲存量測" }).click();
  await expect(page.getByTestId("metric-card")).toHaveCount(2);

  await page.getByTestId("analytics-link").click();
  await expect(page).toHaveURL(/\/analytics\?person_id=/);
  await expect(heartRateCard).toContainText("第一筆：72 次/分");
  await expect(heartRateCard).toContainText("最新：76 次/分");
  await expect(heartRateCard).toContainText("2 筆資料");
  await expect(heartRateCard).toContainText("資料太少，看不出趨勢");
  await expect(heartRateCard).toContainText("每天的典型變化：無法計算");
});

test("Health Analytics charts readings, lab results and periods", async ({ page }) => {
  const marker = Date.now();
  await register(page, `analytics-charts-${marker}@example.com`, "Chart Owner");
  const personId = await page.getByTestId("person-card").first().getAttribute("data-person-id");
  const weights = [70, 70.2, 69.9, 70.1, 90];
  for (const [index, weight] of weights.entries()) {
    await post(page, `/persons/${personId}/metrics`, {
      recorded_at: daysAgo(weights.length - index),
      weight_kg: weight,
      systolic_bp_mm_hg: 120 + index * 3,
      diastolic_bp_mm_hg: 80,
    });
  }
  const glucose = [
    { days: 60, value: 92, unit: "mg/dL" },
    { days: 50, value: 98, unit: "mg/dL" },
    { days: 40, value: 104, unit: "mg/dL" },
    { days: 20, value: 5.6, unit: "mmol/L" },
  ];
  for (const { days, value, unit } of glucose) {
    const report = await post(page, `/persons/${personId}/reports`, {
      schema_version: "healthy.health-report.v1",
      source_name: "Synthetic Chart Lab",
      reported_at: daysAgo(days),
      observations: [
        { code: "GLUCOSE", display_name: "Fasting glucose", value_numeric: value, unit },
      ],
    });
    await post(page, `/persons/${personId}/reports/${report.id}/confirm`);
  }

  await page.goto(`/analytics?person_id=${personId}`);

  // One unusual last weight is visible on the chart but is not called an increase.
  const weightCard = page.locator('[data-analytics-metric="weight_kg"]');
  await expect(weightCard.getByTestId("analytics-chart")).toBeVisible();
  await expect(weightCard.getByTestId("analytics-point")).toHaveCount(5);
  await expect(weightCard).toContainText("穩定");
  await expect(weightCard).toContainText("中位數：70.1 公斤");
  await expect(weightCard).toContainText("範圍：69.9 公斤 到 90 公斤");

  const readout = weightCard.getByTestId("analytics-readout");
  await expect(readout).toContainText("選一個點");
  await weightCard.getByTestId("analytics-point").last().click();
  await expect(readout).toContainText("90 公斤");
  await expect(readout).toContainText("來源：手動輸入");
  await expect(readout).toContainText(String(new Date(daysAgo(1)).getFullYear()));

  const weightChart = weightCard.getByRole("slider", { name: /體重圖表，共 5 筆讀數/ });
  await weightChart.press("ArrowLeft");
  await expect(readout).toContainText("70.1 公斤");
  await expect(weightChart).toHaveAttribute("aria-valuetext", /70\.1 公斤。來源：手動輸入$/);

  await weightCard.getByTestId("analytics-table-toggle").click();
  await expect(weightCard.getByTestId("analytics-table").locator("tbody tr")).toHaveCount(5);

  // Systolic and diastolic share one chart and one readout.
  const pressureCard = page.locator(
    '[data-testid="analytics-card"][data-analytics-metric="blood_pressure"]',
  );
  await expect(pressureCard.getByTestId("analytics-chart")).toHaveCount(1);
  await expect(pressureCard.getByTestId("analytics-point")).toHaveCount(10);
  await pressureCard.getByTestId("analytics-point").first().click();
  await expect(pressureCard.getByTestId("analytics-readout")).toContainText(
    "收縮壓 120 mmHg、舒張壓 80 mmHg",
  );
  await expect(
    pressureCard.locator('[data-analytics-metric="systolic_bp_mm_hg"]'),
  ).toContainText("上升");
  await expect(
    pressureCard.locator('[data-analytics-metric="diastolic_bp_mm_hg"]'),
  ).toContainText("穩定");

  // The same lab code in two units is two charts, each saying so.
  await expect(page.getByTestId("analytics-lab-card")).toHaveCount(2);
  const milligrams = page.locator(
    '[data-analytics-lab-code="GLUCOSE"][data-analytics-lab-unit="mg/dL"]',
  );
  const millimoles = page.locator(
    '[data-analytics-lab-code="GLUCOSE"][data-analytics-lab-unit="mmol/L"]',
  );
  await expect(milligrams.getByTestId("analytics-point")).toHaveCount(3);
  await expect(milligrams).toContainText("上升");
  await expect(milligrams.getByTestId("analytics-lab-unit-note")).toContainText("mmol/L");
  await expect(millimoles.getByTestId("analytics-point")).toHaveCount(1);
  await expect(millimoles).toContainText("資料太少，看不出趨勢");
  await milligrams.getByTestId("analytics-point").first().click();
  await expect(milligrams.getByTestId("analytics-readout")).toContainText("92 mg/dL");
  await expect(milligrams.getByTestId("analytics-readout")).toContainText(
    "來源：報告：Synthetic Chart Lab",
  );

  await page.getByTestId("analytics-period").selectOption("30");
  await expect(page.getByTestId("analytics-lab-card")).toHaveCount(1);
  await expect(milligrams).toHaveCount(0);
  await expect(weightCard.getByTestId("analytics-point")).toHaveCount(5);
  await expect(readout).toContainText("選一個點");
  await page.getByTestId("analytics-period").selectOption("1826");
  await expect(milligrams.getByTestId("analytics-point")).toHaveCount(3);

  await page.setViewportSize({ width: 320, height: 720 });
  await expect(weightCard.getByTestId("analytics-chart")).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});

test("empty Health Analytics shows an explicit empty state", async ({ page }) => {
  const marker = Date.now();
  await register(page, `empty-analytics-owner-${marker}@example.com`, "Empty Analytics Owner");
  await openTab(page, "紀錄");
  await page.getByTestId("analytics-link").click();

  await expect(page.getByTestId("analytics-grid")).toBeVisible();
  await expect(page.getByTestId("analytics-card")).toHaveCount(6);
  await expect(page.getByTestId("analytics-no-data")).toHaveCount(6);
  await expect(page.getByTestId("analytics-labs-empty")).toBeVisible();
  await expect(page.getByTestId("analytics-chart")).toHaveCount(0);
  await expect(page.getByText(/^第一筆：/)).toHaveCount(0);
});
