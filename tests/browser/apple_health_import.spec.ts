import { expect, test, type Page } from "@playwright/test";
import { addPerson, openTab, sidewaysScroll } from "./home";

const password = "Synthetic-Only-Password-42";

function record(type: string, value: string, unit: string, start: string, end = start): string {
  return `<Record type="${type}" sourceName="iPhone"${unit ? ` unit="${unit}"` : ""} startDate="${start} +0800" endDate="${end} +0800" value="${value}"/>`;
}

const quantity = "HKQuantityTypeIdentifier";
const sleep = "HKCategoryTypeIdentifierSleepAnalysis";
const exportXml = [
  '<?xml version="1.0" encoding="UTF-8"?>',
  "<!DOCTYPE HealthData [<!ELEMENT HealthData (ExportDate,Record*)>]>",
  '<HealthData locale="zh_TW"><ExportDate value="2025-06-04 12:00:00 +0800"/>',
  record(`${quantity}BodyMass`, "154", "lb", "2025-06-01 07:00:00"),
  record(`${quantity}BodyMass`, "154", "", "2025-06-02 07:00:00"),
  record(`${quantity}BloodPressureSystolic`, "120", "mmHg", "2025-06-01 07:05:00"),
  record(`${quantity}BloodPressureDiastolic`, "80", "mmHg", "2025-06-01 07:05:00"),
  record(`${quantity}StepCount`, "6000", "count", "2025-06-01 09:00:00", "2025-06-01 09:50:00"),
  record(`${quantity}StepCount`, "5000", "count", "2025-06-02 09:00:00", "2025-06-02 09:50:00"),
  record(
    sleep,
    "HKCategoryValueSleepAnalysisAsleepCore",
    "",
    "2025-05-31 23:00:00",
    "2025-06-01 06:30:00",
  ),
  record(`${quantity}DietaryWater`, "200", "mL", "2025-06-01 08:00:00"),
  "</HealthData>",
].join("\n");

async function register(page: Page, displayName: string): Promise<void> {
  await page.goto("/");
  const form = page.getByTestId("register-form");
  await form.getByLabel("電子郵件").fill(`apple-${crypto.randomUUID()}@example.com`);
  await form.getByLabel("密碼").fill(password);
  await form.getByLabel("你的名稱").fill(displayName);
  await form.getByRole("button", { name: "註冊" }).click();
  await expect(page.getByTestId("today-section")).toBeVisible();
}

async function choose(page: Page, contents: string): Promise<void> {
  await page.getByTestId("apple-health-file-input").setInputFiles({
    name: "export.xml",
    mimeType: "text/xml",
    buffer: Buffer.from(contents),
  });
}

async function expectNoSidewaysScroll(page: Page): Promise<void> {
  expect(await sidewaysScroll(page)).toEqual({ overflow: 0, tooWide: [] });
}

test("an iPhone export is previewed, confirmed, and adds nothing the second time", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") {
      consoleErrors.push(message.text());
    }
  });
  await page.setViewportSize({ width: 320, height: 720 });
  await register(page, "Export Owner");
  await openTab(page, "資料");
  const card = page.getByTestId("apple-health-card");
  await card.getByTestId("apple-health-export-steps").locator("summary").click();
  await expect(card.getByTestId("apple-health-export-steps")).toContainText("輸出所有健康資料");
  await card.getByTestId("apple-health-methods").locator("summary").click();
  await expect(card.getByTestId("apple-health-methods")).toContainText("當日心率中位數");
  await expectNoSidewaysScroll(page);

  await card.getByTestId("apple-health-preview-button").click();
  await expect(page.getByRole("alert").first()).toContainText("請先選擇從 iPhone 匯出的檔案");

  // The preview says what would happen and writes nothing.
  const metricCards = page.getByTestId("metric-list").getByTestId("metric-card");
  await choose(page, exportXml);
  await card.getByTestId("apple-health-preview-button").click();
  const total = card.getByTestId("apple-health-total");
  await expect(total).toHaveText("會新增 5 筆，已匯入過 0 筆，略過 1 筆。");
  await expect(card.getByTestId("apple-health-kind-steps")).toContainText(
    "2 天，2025/6/1 到 2025/6/2",
  );
  await expect(card.getByTestId("apple-health-kind-weight")).toContainText("新增 1 筆");
  await expect(card.getByTestId("apple-health-kind-weight")).toContainText("略過 1 筆：沒有單位");
  await expect(card.getByTestId("apple-health-kind-heart_rate")).toContainText(
    "檔案裡沒有可以用的資料",
  );
  await expect(card.getByTestId("apple-health-ignored")).toContainText("1 筆");
  await expectNoSidewaysScroll(page);
  await expect(metricCards).toHaveCount(0);

  await card.getByTestId("apple-health-cancel-button").click();
  await expect(card.getByTestId("apple-health-summary")).toHaveCount(0);
  await expect(metricCards).toHaveCount(0);

  await card.getByTestId("apple-health-preview-button").click();
  await card.getByTestId("apple-health-confirm-button").click();
  await expect(total).toHaveText("新增 5 筆，已匯入過 0 筆，略過 1 筆。");
  await expect(card.getByTestId("apple-health-confirm-button")).toHaveCount(0);
  await openTab(page, "紀錄");
  await expect(metricCards).toHaveCount(5);
  const weight = metricCards.filter({ hasText: "69.85 公斤" });
  await expect(weight).toHaveCount(1);
  await expect(weight.getByTestId("metric-source-badge")).toHaveText("Apple 健康");
  await expect(metricCards.filter({ hasText: "120/80 mmHg" })).toHaveCount(1);
  await expect(metricCards.filter({ hasText: "7.5 小時" })).toHaveCount(1);
  await expectNoSidewaysScroll(page);

  // Void one day; the same file then has nothing new and does not bring it back.
  await metricCards.filter({ hasText: "5,000 步" }).getByTestId("void-metric-button").click();
  await expect(metricCards).toHaveCount(4);
  await openTab(page, "資料");
  await choose(page, exportXml);
  await card.getByTestId("apple-health-preview-button").click();
  await expect(total).toHaveText("會新增 0 筆，已匯入過 4 筆，略過 2 筆。");
  await expect(card.getByTestId("apple-health-kind-steps")).toContainText("你已經作廢它們");
  await expect(card.getByTestId("apple-health-nothing-new")).toBeVisible();
  await expect(card.getByTestId("apple-health-confirm-button")).toHaveCount(0);
  await expectNoSidewaysScroll(page);
  await expect(metricCards).toHaveCount(4);
  expect(consoleErrors.filter((text) => !text.includes("401"))).toEqual([]);

  // Another family member starts with an empty card and no records.
  await addPerson(page, "Family Member");
  await page.getByTestId("person-card").filter({ hasText: "Family Member" }).click();
  await expect(card).toContainText("為Family Member匯入");
  await expect(card.getByTestId("apple-health-summary")).toHaveCount(0);
  await expect(page.getByTestId("metric-empty-state")).toHaveCount(1);
  await expect(metricCards).toHaveCount(0);
});

test("a file that is not an iPhone export is explained in Chinese", async ({ page }) => {
  await register(page, "Wrong File Owner");
  await openTab(page, "資料");
  const alert = page.getByRole("alert").first();
  await choose(page, "recorded_at,steps\n");
  await page.getByTestId("apple-health-preview-button").click();
  await expect(alert).toContainText("這不是 iPhone「健康」App 匯出的檔案");
  await expect(page.getByTestId("apple-health-summary")).toHaveCount(0);
  await choose(page, exportXml.replace("[<!ELEMENT", '[<!ENTITY a "b"><!ELEMENT'));
  await expect(alert).not.toContainText("這不是");
  await page.getByTestId("apple-health-preview-button").click();
  await expect(alert).toContainText("為了安全沒有匯入");
});

test("a long list of imported records opens a part at a time", async ({ page }) => {
  await register(page, "Long List Owner");
  await openTab(page, "資料");
  const start = Date.UTC(2025, 0, 1);
  const weights = Array.from({ length: 130 }, (_, index) => {
    const day = new Date(start + index * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
    return record(`${quantity}BodyMass`, "70", "kg", `${day} 07:00:00`);
  });
  await choose(page, `<HealthData>${weights.join("")}</HealthData>`);
  await page.getByTestId("apple-health-preview-button").click();
  await expect(page.getByTestId("apple-health-confirm-button")).toHaveText("確認匯入 130 筆");
  await page.getByTestId("apple-health-confirm-button").click();
  await expect(page.getByTestId("apple-health-total")).toContainText("新增 130 筆");
  await openTab(page, "紀錄");
  const metricCards = page.getByTestId("metric-list").getByTestId("metric-card");
  await expect(metricCards).toHaveCount(100);
  const more = page.getByTestId("show-more-button");
  await expect(more).toHaveText("顯示更多（目前 100 筆，共 130 筆）");
  await more.click();
  await expect(metricCards).toHaveCount(130);
  await expect(more).toHaveCount(0);

  await page.getByTestId("history-link").click();
  await expect(page.getByTestId("history-item")).toHaveCount(100);
  await page.getByTestId("show-more-button").click();
  await expect(page.getByTestId("history-item")).toHaveCount(130);
});
