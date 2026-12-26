import { expect, test, type Page } from "@playwright/test";

const password = "Synthetic-Only-Password-42";

async function register(
  page: Page,
  email: string,
  displayName: string,
): Promise<void> {
  await page.goto("/");
  await page.getByTestId("register-form").getByLabel("Email").fill(email);
  await page.getByTestId("register-form").getByLabel("Password").fill(password);
  await page
    .getByTestId("register-form")
    .getByLabel("Your display name")
    .fill(displayName);
  await page.getByRole("button", { name: "Register securely" }).click();
  await expect(page.getByText("Session active")).toBeVisible();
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

  const metricForm = page.getByTestId("metric-form");
  await metricForm
    .locator('input[name="recorded_at"]')
    .fill(new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString().slice(0, 16));
  await metricForm.locator('input[name="heart_rate_bpm"]').fill("72");
  await metricForm.locator('input[name="weight_kg"]').fill("70");
  await metricForm.getByRole("button", { name: "Save metric" }).click();
  await expect(page.getByTestId("metric-card")).toHaveCount(1);

  await page.getByTestId("analytics-link").click();
  await expect(page).toHaveURL(/\/analytics\?person_id=/);
  await expect(page.getByRole("heading", { name: "Health Analytics" })).toBeVisible();
  await expect(page.getByTestId("analytics-grid")).toBeVisible();
  await expect(page.getByTestId("analytics-card")).toHaveCount(6);

  const heartRateCard = page.locator(
    '[data-testid="analytics-card"][data-analytics-metric="heart_rate_bpm"]',
  );
  await expect(heartRateCard).toContainText("Latest: 72 bpm");
  await expect(heartRateCard).not.toContainText("First:");
  await expect(heartRateCard).toContainText("Not enough data for trend");
  await expect(heartRateCard).toContainText("1 data point(s)");
  await expect(heartRateCard).toContainText(
    "Typical change over this period: Not available",
  );
  await expect(heartRateCard).toContainText("Typical daily change: Not available");

  await page.getByTestId("analytics-period").selectOption("365");
  await expect(page.getByTestId("analytics-period")).toHaveValue("365");
  await expect(heartRateCard).toContainText("Latest: 72 bpm");

  await page.getByRole("link", { name: "Back to Today" }).click();
  await page.getByTestId("person-card").first().click();
  const nextMetricForm = page.getByTestId("metric-form");
  await nextMetricForm
    .locator('input[name="recorded_at"]')
    .fill(new Date(Date.now() - 12 * 60 * 60 * 1000).toISOString().slice(0, 16));
  await nextMetricForm.locator('input[name="heart_rate_bpm"]').fill("76");
  await nextMetricForm.getByRole("button", { name: "Save metric" }).click();
  await expect(page.getByTestId("metric-card")).toHaveCount(2);

  await page.getByTestId("analytics-link").click();
  await expect(page).toHaveURL(/\/analytics\?person_id=/);
  await expect(heartRateCard).toContainText("First: 72 bpm");
  await expect(heartRateCard).toContainText("Latest: 76 bpm");
  await expect(heartRateCard).toContainText("2 data point(s)");
  await expect(heartRateCard).toContainText("Not enough data for trend");
  await expect(heartRateCard).toContainText("Typical daily change: Not available");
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
  await expect(weightCard).toContainText("Stable");
  await expect(weightCard).toContainText("Median: 70.1 kg");
  await expect(weightCard).toContainText("Range: 69.9 kg to 90 kg");

  const readout = weightCard.getByTestId("analytics-readout");
  await expect(readout).toContainText("Select a point");
  await weightCard.getByTestId("analytics-point").last().click();
  await expect(readout).toContainText("90 kg");
  await expect(readout).toContainText("Source: Manual");
  await expect(readout).toContainText(String(new Date(daysAgo(1)).getFullYear()));

  const weightChart = weightCard.getByRole("slider", { name: /Weight chart, 5 reading/ });
  await weightChart.press("ArrowLeft");
  await expect(readout).toContainText("70.1 kg");
  await expect(weightChart).toHaveAttribute("aria-valuetext", /70\.1 kg\. Source: Manual$/);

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
    "Systolic blood pressure 120 mmHg, Diastolic blood pressure 80 mmHg",
  );
  await expect(
    pressureCard.locator('[data-analytics-metric="systolic_bp_mm_hg"]'),
  ).toContainText("Increasing");
  await expect(
    pressureCard.locator('[data-analytics-metric="diastolic_bp_mm_hg"]'),
  ).toContainText("Stable");

  // The same lab code in two units is two charts, each saying so.
  await expect(page.getByTestId("analytics-lab-card")).toHaveCount(2);
  const milligrams = page.locator(
    '[data-analytics-lab-code="GLUCOSE"][data-analytics-lab-unit="mg/dL"]',
  );
  const millimoles = page.locator(
    '[data-analytics-lab-code="GLUCOSE"][data-analytics-lab-unit="mmol/L"]',
  );
  await expect(milligrams.getByTestId("analytics-point")).toHaveCount(3);
  await expect(milligrams).toContainText("Increasing");
  await expect(milligrams.getByTestId("analytics-lab-unit-note")).toContainText("mmol/L");
  await expect(millimoles.getByTestId("analytics-point")).toHaveCount(1);
  await expect(millimoles).toContainText("Not enough data for trend");
  await milligrams.getByTestId("analytics-point").first().click();
  await expect(milligrams.getByTestId("analytics-readout")).toContainText("92 mg/dL");
  await expect(milligrams.getByTestId("analytics-readout")).toContainText(
    "Source: Report: Synthetic Chart Lab",
  );

  await page.getByTestId("analytics-period").selectOption("30");
  await expect(page.getByTestId("analytics-lab-card")).toHaveCount(1);
  await expect(milligrams).toHaveCount(0);
  await expect(weightCard.getByTestId("analytics-point")).toHaveCount(5);
  await expect(readout).toContainText("Select a point");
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
  await page.getByTestId("analytics-link").click();

  await expect(page.getByTestId("analytics-grid")).toBeVisible();
  await expect(page.getByTestId("analytics-card")).toHaveCount(6);
  await expect(page.getByTestId("analytics-no-data")).toHaveCount(6);
  await expect(page.getByTestId("analytics-labs-empty")).toBeVisible();
  await expect(page.getByTestId("analytics-chart")).toHaveCount(0);
  await expect(page.getByText(/^First:/)).toHaveCount(0);
});
