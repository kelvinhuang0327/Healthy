import { expect, test, type Page } from "@playwright/test";
import { addPerson, openTab } from "./home";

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

test("selected Person can backdate symptoms and see a newest-first timeline", async ({
  page,
}) => {
  const marker = Date.now();
  const email = `symptoms-owner-${marker}@example.com`;
  await register(page, email, "Symptoms Owner");

  await page.getByTestId("person-card").first().click();
  await expect(page.getByTestId("selected-person-pill")).toBeVisible();

  await openTab(page, "紀錄");
  const timeline = page.getByTestId("symptom-list");
  await expect(timeline.getByTestId("symptom-empty-state")).toHaveText(
    "還沒有症狀紀錄。",
  );

  const symptomForm = page.getByTestId("symptom-form");
  await symptomForm.getByLabel("症狀").fill("Headache");
  await symptomForm.locator('input[name="occurred_at"]').fill("2026-07-20T09:30");
  await symptomForm.getByLabel("嚴重程度（1 到 5）").fill("2");
  await symptomForm.getByLabel("持續時間（分鐘，選填）").fill("45");
  await symptomForm.getByLabel("大約開始日期（選填）").fill("2026-01-01");
  await symptomForm.getByLabel("大約持續天數（選填）").fill("240");
  await symptomForm.getByLabel("備註").fill("Backdated first symptom");
  await symptomForm.getByRole("button", { name: "儲存症狀" }).click();

  await expect(timeline.getByTestId("symptom-card")).toHaveCount(1);
  await expect(timeline.getByTestId("symptom-empty-state")).toHaveCount(0);
  await expect(timeline.getByTestId("symptom-card").first()).toContainText("Headache");
  await expect(timeline.getByTestId("symptom-card").first()).toContainText("嚴重程度 2/5");
  await expect(timeline.getByTestId("symptom-card").first()).toContainText("45 分鐘");
  await expect(timeline.getByTestId("symptom-card").first()).toContainText("大約 240 天");
  await expect(timeline.getByTestId("symptom-card").first()).toContainText(
    "Backdated first symptom",
  );

  await symptomForm.getByLabel("症狀").fill("Nausea");
  await symptomForm.locator('input[name="occurred_at"]').fill("2026-07-21T10:00");
  await symptomForm.getByLabel("嚴重程度（1 到 5）").fill("4");
  await symptomForm.getByRole("button", { name: "儲存症狀" }).click();

  const cards = timeline.getByTestId("symptom-card");
  await expect(cards).toHaveCount(2);
  await expect(cards.nth(0)).toContainText("Nausea");
  await expect(cards.nth(0)).toContainText("嚴重程度 4/5");
  await expect(cards.nth(1)).toContainText("Headache");

  const metricForm = page.getByTestId("metric-form");
  await metricForm.locator('input[name="heart_rate_bpm"]').fill("70");
  await metricForm.getByRole("button", { name: "儲存量測" }).click();
  await expect(page.getByTestId("metric-card")).toContainText("70 次/分");

  await addPerson(page, "Family Person");
  await expect(page.getByTestId("person-card")).toHaveCount(2);

  await page.getByRole("button", { name: "登出" }).click();
  await expect(page.getByTestId("login-form")).toBeVisible();
  await page.getByTestId("login-form").getByLabel("電子郵件").fill(email);
  await page.getByTestId("login-form").getByLabel("密碼").fill(password);
  await page.getByRole("button", { name: "登入" }).click();
  await expect(page.getByTestId("session-email")).toHaveText(email);
  await expect(page.getByTestId("person-card")).toHaveCount(2);
});
