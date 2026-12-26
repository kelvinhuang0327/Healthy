import { expect, test, type Page } from "@playwright/test";
import { openTab, sidewaysScroll } from "./home";

const password = "Synthetic-Only-Password-42";

async function register(page: Page, email: string, displayName: string): Promise<string> {
  await page.goto("/");
  const form = page.getByTestId("register-form");
  await form.getByLabel("電子郵件").fill(email);
  await form.getByLabel("密碼").fill(password);
  await form.getByLabel("你的名稱").fill(displayName);
  await page.getByRole("button", { name: "註冊" }).click();
  await expect(page.getByText("已登入")).toBeVisible();
  const person = page.getByTestId("person-card").first();
  return (await person.getAttribute("data-person-id")) ?? "";
}

function localInputDaysAgo(page: Page, days: number): Promise<string> {
  return page.evaluate((daysAgo) => {
    const date = new Date(Date.now() - daysAgo * 24 * 60 * 60 * 1000);
    date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
    return date.toISOString().slice(0, 16);
  }, days);
}

async function addWeight(page: Page, daysAgo: number, weight: string): Promise<void> {
  const cards = page.getByTestId("metric-list").getByTestId("metric-card");
  const count = await cards.count();
  const form = page.getByTestId("metric-form");
  await form.locator('input[name="recorded_at"]').fill(await localInputDaysAgo(page, daysAgo));
  await form.locator('input[name="weight_kg"]').fill(weight);
  await form.getByRole("button", { name: "儲存量測" }).click();
  await expect(cards).toHaveCount(count + 1);
}

test("a wrong measurement can be voided, stops changing the trend, and can be restored", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource:")) {
      consoleErrors.push(message.text());
    }
  });
  const personId = await register(page, `void-owner-${Date.now()}@example.com`, "Void Owner");
  await openTab(page, "資料");
  await expect(page.getByTestId("voided-empty-state")).toBeVisible();

  await openTab(page, "紀錄");
  for (const [daysAgo, weight] of [[8, "70"], [6, "72"], [4, "74"]] as const) {
    await addWeight(page, daysAgo, weight);
  }
  await addWeight(page, 2, "40");

  const weightCard = page.locator('[data-analytics-metric="weight_kg"]');
  await page.goto(`/analytics?person_id=${personId}`);
  await expect(weightCard).toContainText("最新：40 公斤");
  await expect(weightCard).toContainText("4 筆資料");
  await expect(weightCard).not.toContainText("上升");

  await page.goto("/");
  const metricList = page.getByTestId("metric-list");
  const metricCards = metricList.getByTestId("metric-card");
  await expect(metricCards).toHaveCount(4);
  await expect(page.getByTestId("today-latest-metric")).toContainText("40 公斤");
  await openTab(page, "紀錄");
  await metricCards.filter({ hasText: "40 公斤" }).getByTestId("void-metric-button").click();

  await expect(metricCards).toHaveCount(3);
  await expect(metricList).not.toContainText("40 公斤");
  await expect(page.getByTestId("today-latest-metric")).toContainText("74 公斤");
  const notice = page.getByTestId("void-notice");
  await expect(notice).toContainText("已作廢 40 公斤");
  await expect(notice.getByTestId("void-undo-button")).toBeFocused();
  const voided = page.getByTestId("voided-record");
  await expect(voided).toHaveCount(1);
  await expect(voided).toContainText("40 公斤");

  // Undo right away, then void again.
  await notice.getByTestId("void-undo-button").click();
  await expect(metricCards).toHaveCount(4);
  await expect(notice).toHaveCount(0);
  await openTab(page, "資料");
  await expect(page.getByTestId("voided-empty-state")).toBeVisible();
  await openTab(page, "紀錄");
  await metricCards.filter({ hasText: "40 公斤" }).getByTestId("void-metric-button").click();
  await expect(voided).toHaveCount(1);

  await page.goto(`/analytics?person_id=${personId}`);
  await expect(weightCard).toContainText("最新：74 公斤");
  await expect(weightCard).toContainText("3 筆資料");
  await expect(weightCard).toContainText("上升");
  await page.goto(`/history?person_id=${personId}`);
  await expect(page.getByTestId("history-item")).toHaveCount(3);

  // Later, the voided list is the way back.
  await page.goto("/");
  await openTab(page, "資料");
  await expect(voided).toHaveCount(1);
  await voided.getByTestId("restore-record-button").click();
  await expect(page.getByTestId("voided-empty-state")).toBeVisible();
  await expect(metricCards).toHaveCount(4);
  await expect(page.getByTestId("today-latest-metric")).toContainText("40 公斤");
  await page.goto(`/analytics?person_id=${personId}`);
  await expect(weightCard).toContainText("最新：40 公斤");
  await expect(weightCard).toContainText("4 筆資料");
  expect(consoleErrors).toEqual([]);
});

test("voided symptoms and imported rows stay voided after another import", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await register(page, `void-import-${Date.now()}@example.com`, "Void Import Owner");

  await openTab(page, "紀錄");
  const symptomForm = page.getByTestId("symptom-form");
  await symptomForm.getByLabel("症狀").fill("Mistyped symptom");
  await symptomForm
    .locator('input[name="occurred_at"]')
    .fill(await localInputDaysAgo(page, 1));
  await symptomForm.getByLabel("嚴重程度（1 到 5）").fill("5");
  await symptomForm.getByRole("button", { name: "儲存症狀" }).click();
  const symptomCards = page.getByTestId("symptom-list").getByTestId("symptom-card");
  await expect(symptomCards).toHaveCount(1);
  await symptomCards.getByTestId("void-symptom-button").click();
  await expect(symptomCards).toHaveCount(0);
  await openTab(page, "今天");
  await expect(page.getByTestId("today-symptoms-empty")).toBeVisible();
  const voided = page.getByTestId("voided-record");
  await expect(voided).toContainText("Mistyped symptom，嚴重程度 5/5");

  const csv = [
    "recorded_at,weight_kg",
    "2026-08-01T08:00:00Z,70",
    "2026-08-02T08:00:00Z,190",
  ].join("\n");
  const importCsv = async () => {
    await openTab(page, "資料");
    await page.getByTestId("metric-csv-text-input").fill(csv);
    await page.getByTestId("metric-csv-submit-button").click();
  };
  const summary = page.getByTestId("metric-csv-summary");
  const metricCards = page.getByTestId("metric-list").getByTestId("metric-card");
  await importCsv();
  await expect(summary).toContainText("新增 2 筆");
  await expect(page.getByTestId("metric-csv-voided")).toHaveCount(0);
  await openTab(page, "紀錄");
  await metricCards.filter({ hasText: "190 公斤" }).getByTestId("void-metric-button").click();
  await expect(metricCards).toHaveCount(1);
  await expect(voided).toHaveCount(2);

  await importCsv();
  await expect(summary).toContainText("新增 0 筆");
  await expect(summary).toContainText("重複或已存在 1 筆");
  await expect(page.getByTestId("metric-csv-voided")).toContainText(
    "略過 1 筆，因為你已經作廢它們",
  );
  await expect(metricCards).toHaveCount(1);
  await expect(voided).toHaveCount(2);

  for (const tab of ["今天", "紀錄", "行動", "資料"] as const) {
    await openTab(page, tab);
    expect(await sidewaysScroll(page), tab).toEqual({ overflow: 0, tooWide: [] });
  }

  await page
    .locator('[data-testid="voided-record"][data-record-collection="symptoms"]')
    .getByTestId("restore-record-button")
    .click();
  await expect(symptomCards).toHaveCount(1);
  await expect(symptomCards).toContainText("Mistyped symptom");
  await expect(voided).toHaveCount(1);
});
