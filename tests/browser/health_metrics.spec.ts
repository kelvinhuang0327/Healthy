import { expect, test, type Page } from "@playwright/test";
import { openTab } from "./home";

const password = "Synthetic-Only-Password-42";

async function register(
  page: Page,
  email: string,
  displayName: string,
): Promise<string> {
  await page.goto("/");
  await page.getByTestId("register-form").getByLabel("電子郵件").fill(email);
  await page.getByTestId("register-form").getByLabel("密碼").fill(password);
  await page
    .getByTestId("register-form")
    .getByLabel("你的名稱")
    .fill(displayName);
  await page.getByRole("button", { name: "註冊" }).click();
  await expect(page.getByText("已登入")).toBeVisible();
  const defaultPerson = page.getByTestId("person-card").first();
  await expect(defaultPerson).toContainText(displayName);
  return (await defaultPerson.getAttribute("data-person-id")) ?? "";
}

test("selected Person can log a health metric and see it in newest-first history", async ({
  page,
}) => {
  const marker = Date.now();
  const email = `metrics-owner-${marker}@example.com`;
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource:")) {
      consoleErrors.push(message.text());
    }
  });

  const personId = await register(page, email, "Metrics Owner");
  await page.getByTestId("person-card").first().click();
  await expect(page.getByTestId("selected-person-pill")).toBeVisible();
  await expect(page.getByTestId("health-score-status")).toHaveText("穩定");

  await openTab(page, "紀錄");
  const metricList = page.getByTestId("metric-list");
  await expect(metricList.getByTestId("metric-empty-state")).toHaveText(
    "還沒有量測紀錄。",
  );

  const form = page.getByTestId("metric-form");
  await form.locator('input[name="recorded_at"]').fill("2026-08-09T08:30");
  await form.locator('input[name="systolic_bp_mm_hg"]').fill("120");
  await form.locator('input[name="diastolic_bp_mm_hg"]').fill("80");
  await form.locator('input[name="heart_rate_bpm"]').fill("72");
  await form.locator('input[name="steps"]').fill("6000");
  await form.locator('input[name="weight_kg"]').fill("70.25");
  await form.locator('input[name="blood_glucose_mg_dl"]').fill("95.5");
  await form.locator('input[name="sleep_hours"]').fill("7.25");
  await form.locator('input[name="note"]').fill("After breakfast");
  await form.getByRole("button", { name: "儲存量測" }).click();

  await expect(metricList.getByTestId("metric-card")).toHaveCount(1);
  await expect(metricList.getByTestId("metric-empty-state")).toHaveCount(0);
  const firstCard = metricList.getByTestId("metric-card").first();
  await expect(firstCard).toContainText("120/80 mmHg");
  await expect(firstCard).toContainText("72 次/分");
  await expect(firstCard).toContainText("6,000 步");
  await expect(firstCard).toContainText("70.25 公斤");
  await expect(firstCard).toContainText("95.5 mg/dL");
  await expect(firstCard).toContainText("7.25 小時");
  await expect(firstCard).toContainText("2026");
  await expect(firstCard).toContainText("After breakfast");
  await expect(page.getByTestId("health-score-value")).toHaveText("97");
  await expect(page.getByTestId("health-score-status")).toHaveText("穩定");
  await expect(page.getByTestId("health-score-coverage")).toContainText("已計入：");
  await expect(page.getByTestId("health-score-coverage")).toContainText(
    "無法取得、沒有計入",
  );

  await form.locator('input[name="heart_rate_bpm"]').fill("65");
  await form.getByRole("button", { name: "儲存量測" }).click();
  await expect(metricList.getByTestId("metric-card")).toHaveCount(2);
  const cards = metricList.getByTestId("metric-card");
  await expect(cards.nth(0)).toContainText("65 次/分");
  await expect(cards.nth(1)).toContainText("72 次/分");

  await page.reload();
  const reloadedMetricList = page.getByTestId("metric-list");
  await expect(reloadedMetricList.getByTestId("metric-card")).toHaveCount(2);
  await expect(
    reloadedMetricList.getByTestId("metric-card").filter({ hasText: "7.25 小時" }),
  ).toHaveCount(1);
  await expect(reloadedMetricList).not.toContainText(/建議|品質|目標|良好|不佳|recommend|quality|target|good|poor/i);

  const foreignPersonStatus = await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/persons/${id}/metrics`, {
      credentials: "same-origin",
    });
    return response.status;
  }, personId);
  expect(foreignPersonStatus).toBe(200);

  expect(consoleErrors).toEqual([]);
});

test("selected Person can import health metrics from CSV, see provenance badges and idempotency summary", async ({
  page,
}) => {
  const marker = Date.now();
  const email = `csv-metrics-${marker}@example.com`;
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource:")) {
      consoleErrors.push(message.text());
    }
  });

  await register(page, email, "CSV Import Owner");
  await page.getByTestId("person-card").first().click();
  await expect(page.getByTestId("selected-person-pill")).toBeVisible();

  // 1. First import via CSV text area
  await openTab(page, "資料");
  const csvImportCard = page.getByTestId("metric-csv-import-card");
  await expect(csvImportCard).toBeVisible();
  const csvData = [
    "recorded_at,systolic_bp_mm_hg,diastolic_bp_mm_hg,heart_rate_bpm,steps,weight_kg,blood_glucose_mg_dl,sleep_hours,note",
    "2026-08-01T08:00:00Z,120,80,72,8000,70.50,95.5,7.50,Imported Morning Check",
    "2026-08-01T12:00:00Z,,,,,70.40,,,Imported Lunch Check",
  ].join("\n");

  await page.getByTestId("metric-csv-text-input").fill(csvData);
  await page.getByTestId("metric-csv-submit-button").click();

  // 2. Summary visible
  const summary = page.getByTestId("metric-csv-summary");
  await expect(summary).toBeVisible();
  await expect(summary).toContainText("新增 2 筆");
  await expect(summary).toContainText("重複或已存在 0 筆");
  await expect(page.getByTestId("today-latest-metric-source")).toHaveText(
    "來源：CSV 匯入",
  );

  // 3. Metric cards display provenance
  await openTab(page, "紀錄");
  const metricList = page.getByTestId("metric-list");
  await expect(metricList.getByTestId("metric-card")).toHaveCount(2);
  const badges = metricList.getByTestId("metric-source-badge");
  await expect(badges.first()).toHaveText("CSV 匯入");

  // Editing an imported row keeps its provenance and original import fingerprint.
  const importedCard = metricList.getByTestId("metric-card").first();
  await importedCard.getByTestId("edit-metric-button").click();
  const importedEditForm = importedCard.getByTestId("metric-edit-form");
  await importedEditForm.locator('input[name="note"]').fill("Corrected imported note");
  await importedEditForm.getByRole("button", { name: "儲存修改" }).click();
  await expect(importedCard.getByTestId("metric-source-badge")).toHaveText("CSV 匯入");
  await expect(importedCard).toContainText("Corrected imported note");
  await expect(metricList.getByTestId("metric-card")).toHaveCount(2);

  // 4. Log manual metric
  const manualForm = page.getByTestId("metric-form");
  await manualForm.locator('input[name="heart_rate_bpm"]').fill("68");
  await manualForm.getByRole("button", { name: "儲存量測" }).click();
  await expect(metricList.getByTestId("metric-card")).toHaveCount(3);
  await expect(metricList.getByTestId("metric-source-badge").first()).toHaveText("手動輸入");
  await expect(page.getByTestId("today-latest-metric-source")).toHaveText(
    "來源：手動輸入",
  );

  // 5. Re-import same CSV -> 0 imported, 2 duplicate, despite the edited display fields.
  await openTab(page, "資料");
  await page.getByTestId("metric-csv-text-input").fill(csvData);
  await page.getByTestId("metric-csv-submit-button").click();
  await expect(summary).toContainText("新增 0 筆");
  await expect(summary).toContainText("重複或已存在 2 筆");
  await expect(metricList.getByTestId("metric-card")).toHaveCount(3);

  // 6. Reload and check localStorage does not contain raw CSV
  await page.reload();
  const localStorageKeys = await page.evaluate(() => Object.keys(localStorage));
  expect(localStorageKeys.filter((k) => k.toLowerCase().includes("csv"))).toEqual([]);

  expect(consoleErrors).toEqual([]);
});
