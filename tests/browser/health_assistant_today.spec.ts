import { expect, test, type Page } from "@playwright/test";
import { openTab, shownDateTime } from "./home";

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

function syntheticPdf(lines: string[]): Buffer {
  const commands = lines.map((line, index) => {
    const escaped = line
      .replaceAll("\\", "\\\\")
      .replaceAll("(", "\\(")
      .replaceAll(")", "\\)");
    return `BT /F1 18 Tf 60 ${730 - index * 28} Td (${escaped}) Tj ET`;
  });
  const stream = Buffer.from(commands.join("\n"), "utf8");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
    `<< /Length ${stream.length} >>\nstream\n${stream.toString("utf8")}\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  const chunks: string[] = ["%PDF-1.4\n"];
  const offsets = [0];
  for (let index = 0; index < objects.length; index += 1) {
    offsets.push(Buffer.byteLength(chunks.join(""), "utf8"));
    chunks.push(`${index + 1} 0 obj\n${objects[index]}\nendobj\n`);
  }
  const xref = Buffer.byteLength(chunks.join(""), "utf8");
  chunks.push(`xref\n0 ${objects.length + 1}\n`);
  chunks.push("0000000000 65535 f \n");
  for (const offset of offsets.slice(1)) {
    chunks.push(`${String(offset).padStart(10, "0")} 00000 n \n`);
  }
  chunks.push(
    `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`,
  );
  return Buffer.from(chunks.join(""), "utf8");
}

test("unified Today view aggregates records and shows evidence-linked guidance", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource:")) {
      consoleErrors.push(message.text());
    }
  });
  page.on("pageerror", (error) => {
    consoleErrors.push(error.message);
  });

  const marker = Date.now();
  const email = `today-owner-${marker}@example.com`;
  const recentSymptomTimestamp = new Date(Date.now() - 24 * 60 * 60 * 1000)
    .toISOString()
    .slice(0, 16);
  await register(page, email, "Today Owner");

  await page.getByTestId("person-card").first().click();
  await expect(page.getByTestId("selected-person-pill")).toBeVisible();

  const todaySection = page.getByTestId("today-section");
  await expect(todaySection.getByTestId("today-latest-metric-empty")).toBeVisible();
  await expect(todaySection.getByTestId("today-symptoms-empty")).toHaveText(
    "最近沒有症狀紀錄。",
  );
  await expect(todaySection.getByTestId("today-actions-empty")).toHaveText(
    "沒有待完成或最近完成的行動。",
  );
  await expect(todaySection.getByTestId("today-outcomes-empty")).toHaveText(
    "最近沒有行動結果。",
  );
  const initialAttention = todaySection.getByTestId("daily-attention-item");
  await expect(initialAttention).toHaveCount(1);
  await expect(initialAttention.first()).toHaveAttribute(
    "data-attention-kind",
    "insufficient_data",
  );
  await expect(todaySection.getByTestId("today-risk-alert-count")).toHaveText(
    "目前警示：0 則",
  );
  await expect(todaySection.getByTestId("today-risk-alerts-empty")).toBeVisible();
  await expect(todaySection.getByTestId("today-action-recommendations-empty")).toBeVisible();
  await expect(todaySection.getByTestId("today-risk-alerts-disclaimer")).toContainText(
    "不是診斷",
  );

  await openTab(page, "紀錄");
  const symptomForm = page.getByTestId("symptom-form");
  await symptomForm.getByLabel("症狀").fill("Backdated headache");
  await symptomForm
    .locator('input[name="occurred_at"]')
    .fill(recentSymptomTimestamp);
  await symptomForm.getByLabel("嚴重程度（1 到 5）").fill("3");
  await symptomForm.getByLabel("持續時間（分鐘，選填）").fill("45");
  await symptomForm.getByLabel("備註").fill("Worse after screen time.");
  await symptomForm.getByRole("button", { name: "儲存症狀" }).click();
  await expect(page.getByTestId("symptom-list").getByTestId("symptom-card")).toHaveCount(1);
  await expect(symptomForm.getByLabel("備註")).toHaveValue("");

  await symptomForm.getByLabel("症狀").fill("Backdated headache");
  await symptomForm
    .locator('input[name="occurred_at"]')
    .fill(new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString().slice(0, 16));
  await symptomForm.getByLabel("嚴重程度（1 到 5）").fill("2");
  await symptomForm.getByRole("button", { name: "儲存症狀" }).click();
  await expect(page.getByTestId("symptom-list").getByTestId("symptom-card")).toHaveCount(2);

  const metricForm = page.getByTestId("metric-form");
  await metricForm.locator('input[name="weight_kg"]').fill("90");
  await metricForm.locator('input[name="heart_rate_bpm"]').fill("70");
  await metricForm.getByRole("button", { name: "儲存量測" }).click();
  await expect(page.getByTestId("metric-list").getByTestId("metric-card")).toHaveCount(1);
  await openTab(page, "今天");
  const latestMetric = todaySection.getByTestId("today-latest-metric");
  await expect(
    latestMetric.getByTestId("today-latest-metric-recorded-at"),
  ).toBeVisible();
  await expect(latestMetric).toContainText("心率：70 次/分");
  await expect(latestMetric).toContainText("體重：90 公斤");
  await expect(latestMetric).not.toContainText("血壓");
  await expect(latestMetric).not.toContainText("步數：");
  await expect(latestMetric).not.toContainText("血糖：");
  await expect(latestMetric).not.toContainText("睡眠時間：");
  await expect(todaySection.getByTestId("today-risk-alerts-empty")).toBeVisible();

  await openTab(page, "紀錄");
  const heightProfile = page.getByTestId("height-profile");
  await heightProfile.getByLabel("身高（公分）").fill("170");
  await heightProfile.getByRole("button", { name: "儲存身高" }).click();
  await expect(page.getByTestId("height-value")).toHaveText("目前身高：170 公分");
  await openTab(page, "今天");
  const riskAlerts = todaySection.getByTestId("today-risk-alert-card");
  await expect(riskAlerts).toHaveCount(1);
  await expect(riskAlerts.first()).toContainText("BMI 肥胖");
  await expect(riskAlerts.first()).toContainText("規則 BMI_OBESE");
  await expect(riskAlerts.first()).toContainText("等級：高");
  await expect(riskAlerts.first()).toContainText("依據：量測紀錄");
  const actionRecommendations = todaySection.getByTestId(
    "today-action-recommendation-card",
  );
  await expect(actionRecommendations).toHaveCount(1);
  await expect(actionRecommendations.first()).toContainText("BMI 訊號");
  await expect(actionRecommendations.first()).toContainText(
    "請查看原始紀錄",
  );
  await expect(actionRecommendations.first()).toContainText("依據：量測紀錄");
  await expect(actionRecommendations.first()).toContainText("不是診斷");

  await openTab(page, "紀錄");
  await metricForm.locator('input[name="systolic_bp_mm_hg"]').fill("145");
  await metricForm.locator('input[name="diastolic_bp_mm_hg"]').fill("95");
  await metricForm.locator('input[name="heart_rate_bpm"]').fill("72");
  await metricForm.locator('input[name="steps"]').fill("8000");
  await metricForm.locator('input[name="sleep_hours"]').fill("7.5");
  await metricForm.locator('input[name="note"]').fill("Recorded after resting.");
  await metricForm.getByRole("button", { name: "儲存量測" }).click();
  await expect(page.getByTestId("metric-list").getByTestId("metric-card")).toHaveCount(2);
  await openTab(page, "今天");
  await expect(latestMetric).toContainText("血壓：145/95 mmHg");
  await expect(latestMetric).toContainText("心率：72 次/分");
  await expect(latestMetric).toContainText("步數：8,000 步");
  await expect(latestMetric).toContainText("睡眠時間：7.5 小時");
  await expect(latestMetric).toContainText("Recorded after resting.");
  await expect(latestMetric).not.toContainText("體重：");
  await expect(latestMetric).not.toContainText("血糖：");
  await expect(riskAlerts).toHaveCount(2);
  await expect(riskAlerts.filter({ hasText: "BP_HIGH" })).toContainText(
    "依據：量測紀錄",
  );
  await expect(actionRecommendations).toHaveCount(2);
  await expect(actionRecommendations.filter({ hasText: "血壓訊號" })).toContainText(
    "來源警示：血壓偏高（BP_HIGH）",
  );

  await openTab(page, "行動");
  const actionForm = page.getByTestId("action-form");
  const dueAtLocal = await page.evaluate(() => {
    const date = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
    const pad = (value: number) => String(value).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  });
  const expectedDueAt = await shownDateTime(page, dueAtLocal);
  await actionForm.getByLabel("標題").fill("Evening walk");
  await actionForm.getByRole("button", { name: "新增行動" }).click();
  const actionList = page.getByTestId("action-list");
  await expect(actionList.getByTestId("action-card")).toHaveCount(1);
  const completedCard = actionList.getByTestId("action-card").filter({
    hasText: "Evening walk",
  });
  await completedCard.getByRole("button", { name: "完成這個行動" }).click();
  await expect(completedCard).toContainText("狀態：已完成");
  const completedAt = await completedCard.getAttribute("data-completed-at");
  expect(completedAt).toBeTruthy();
  const expectedCompletedAt = await shownDateTime(page, completedAt as string);

  await actionForm.getByLabel("標題").fill("Track blood pressure");
  await actionForm.locator('input[name="due_at"]').fill(dueAtLocal);
  await actionForm.getByRole("button", { name: "新增行動" }).click();
  await expect(actionList.getByTestId("action-card")).toHaveCount(2);

  await actionForm.getByLabel("標題").fill("Unscheduled action");
  await actionForm.getByRole("button", { name: "新增行動" }).click();
  await expect(actionList.getByTestId("action-card")).toHaveCount(3);

  const outcomeForm = page.getByTestId("outcome-form");
  await expect(outcomeForm).toBeVisible();
  await outcomeForm.getByLabel("備註").fill("Felt noticeably better.");
  await outcomeForm.getByRole("button", { name: "儲存結果" }).click();

  await openTab(page, "今天");
  await expect(todaySection.getByTestId("today-symptoms-empty")).toHaveCount(0);
  const todaySymptomCards = todaySection.getByTestId("today-symptom-card");
  await expect(todaySymptomCards).toHaveCount(2);
  await expect(todaySymptomCards.first()).toContainText("Backdated headache");
  await expect(todaySymptomCards.first()).toContainText("嚴重程度 3/5");
  await expect(todaySymptomCards.first()).toContainText("持續 45 分鐘");
  await expect(todaySymptomCards.first()).toContainText("備註：Worse after screen time.");
  await expect(todaySymptomCards.first()).toContainText(/\d{4}\/\d{1,2}\/\d{1,2}/);
  await expect(todaySymptomCards.nth(1)).toContainText("Backdated headache");
  await expect(todaySymptomCards.nth(1)).toContainText("嚴重程度 2/5");
  await expect(todaySymptomCards.nth(1)).not.toContainText("持續");
  await expect(todaySymptomCards.nth(1)).not.toContainText("備註：");
  await expect(todaySymptomCards.nth(1)).toContainText(/\d{4}\/\d{1,2}\/\d{1,2}/);
  await expect(todaySection.getByTestId("today-action-card")).toHaveCount(3);
  const completedTodayAction = todaySection
    .getByTestId("today-action-card")
    .filter({ hasText: "Evening walk" });
  await expect(completedTodayAction).toContainText(
    `${expectedCompletedAt} 完成`,
  );
  await expect(completedTodayAction).not.toContainText("期限");
  const dueTodayAction = todaySection
    .getByTestId("today-action-card")
    .filter({ hasText: "Track blood pressure" });
  await expect(dueTodayAction).toContainText(`期限 ${expectedDueAt}`);
  // A plain " 完成" is trimmed and would match 待完成, so look for a completion time.
  await expect(dueTodayAction).not.toContainText(/\d\s完成/);
  const unscheduledTodayAction = todaySection
    .getByTestId("today-action-card")
    .filter({ hasText: "Unscheduled action" });
  await expect(unscheduledTodayAction).toContainText("Unscheduled action · 待完成");
  await expect(unscheduledTodayAction).not.toContainText("期限");
  await expect(unscheduledTodayAction).not.toContainText(/\d\s完成/);
  const todayActionText = await todaySection.getByTestId("today-action-list").innerText();
  expect(todayActionText).toContain("已完成");
  expect(todayActionText).toContain("待完成");
  await expect(todaySection.getByTestId("today-actions-empty")).toHaveCount(0);
  await expect(todaySection.getByTestId("today-outcomes-empty")).toHaveCount(0);
  await expect(todaySection.getByTestId("today-outcome-card")).toHaveCount(1);
  const outcomeCard = todaySection.getByTestId("today-outcome-card").first();
  await expect(outcomeCard).toContainText("行動：Evening walk");
  await expect(outcomeCard).toContainText("Felt noticeably better.");
  await expect(outcomeCard).toContainText(/\d{4}\/\d{1,2}\/\d{1,2}/);
  await expect(todaySection.getByTestId("today-latest-metric")).toBeVisible();

  const attentionKinds = await todaySection
    .getByTestId("daily-attention-item")
    .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-attention-kind")));
  expect(attentionKinds).toContain("symptom_recently_reported");
  expect(attentionKinds).toContain("action_open_or_due");
  expect(attentionKinds).toContain("outcome_recorded");
  expect(attentionKinds).not.toContain("insufficient_data");

  await openTab(page, "資料");
  await page.getByTestId("reports-link").click();
  await expect(page.getByTestId("reports-page")).toBeVisible();
  await page.getByTestId("report-file-input").setInputFiles({
    name: "pending-insights.pdf",
    mimeType: "application/pdf",
    buffer: syntheticPdf([
      "Source: Pending Insights Lab",
      `Report Date: ${new Date().toISOString().slice(0, 10)}`,
      "Pending insights glucose: 101 mg/dL (65-99)",
    ]),
  });
  await page.getByTestId("report-upload-button").click();
  const pendingReport = page
    .getByTestId("report-intake-card")
    .filter({ hasText: "Pending Insights Lab" });
  await expect(pendingReport).toHaveAttribute("data-intake-status", "pending_review");

  await page.getByRole("link", { name: "回到今天" }).click();
  await expect(todaySection).toBeVisible();
  await expect(todaySection).not.toContainText("Pending insights glucose");

  await openTab(page, "資料");
  await page.getByTestId("reports-link").click();
  await expect(page.getByTestId("report-review-section")).toBeVisible();
  await page.getByTestId("report-review-save").click();
  await page.getByTestId("report-review-confirm").click();
  await expect(page.getByTestId("confirmed-health-report")).toBeVisible();

  await page.getByRole("link", { name: "回到今天" }).click();
  await expect(todaySection).toBeVisible();
  await expect(todaySection.getByTestId("today-insight-card")).toHaveCount(3);
  await expect(
    todaySection
      .getByTestId("today-insight-card")
      .filter({ hasText: "心率從 70 次/分 變成 72 次/分。" }),
  ).toBeVisible();
  await expect(
    todaySection
      .getByTestId("today-insight-card")
      .filter({ hasText: "「Backdated headache」出現在 2 筆症狀紀錄中。" }),
  ).toBeVisible();
  const confirmedInsight = todaySection
    .getByTestId("today-insight-card")
    .filter({ hasText: "Pending insights glucose" });
  await expect(confirmedInsight).toContainText("來源：Pending Insights Lab");
  await expect(confirmedInsight.getByRole("link", { name: "在健康歷程查看依據" })).toBeVisible();

  const symptomItem = todaySection.locator(
    '[data-testid="daily-attention-item"][data-attention-kind="symptom_recently_reported"]',
  );
  await expect(symptomItem).toHaveAttribute("data-attention-confidence", /low|medium|high/);
  await expect(symptomItem.getByTestId("daily-attention-evidence-count")).toBeVisible();
  const evidenceCount = await symptomItem
    .getByTestId("daily-attention-evidence-count")
    .textContent();
  expect(Number(evidenceCount)).toBeGreaterThan(0);

  const firstSnapshot = await todaySection.innerText();
  await todaySection.getByTestId("today-refresh-button").click();
  await page.waitForTimeout(200);
  const secondSnapshot = await todaySection.innerText();
  const stripGeneratedAt = (text: string) =>
    text.replace(/\d{4}\/.*? 更新 ·/s, "更新 ·");
  expect(stripGeneratedAt(secondSnapshot)).toBe(stripGeneratedAt(firstSnapshot));

  const storage = await page.evaluate(() => ({ ...localStorage }));
  const serializedStorage = JSON.stringify(storage);
  expect(Object.keys(storage).join(" ")).not.toMatch(/symptom|action|outcome|metric|assistant/i);
  expect(serializedStorage).not.toContain("Backdated headache");
  expect(serializedStorage).not.toContain("Felt noticeably better.");

  expect(consoleErrors).toEqual([]);

  await confirmedInsight.getByRole("link", { name: "在健康歷程查看依據" }).click();
  await expect(page).toHaveURL(/\/history\?person_id=/);
});

test("Today recommendation acceptance is explicit, idempotent, and reload-safe", async ({
  page,
}) => {
  const marker = Date.now();
  await register(page, `recommendation-owner-${marker}@example.com`, "Recommendation Owner");

  await page.getByTestId("person-card").first().click();
  const todaySection = page.getByTestId("today-section");
  await expect(todaySection.getByTestId("today-action-recommendations-empty")).toBeVisible();

  await openTab(page, "紀錄");
  const metricForm = page.getByTestId("metric-form");
  await metricForm.locator('input[name="systolic_bp_mm_hg"]').fill("145");
  await metricForm.locator('input[name="diastolic_bp_mm_hg"]').fill("95");
  await metricForm.locator('input[name="heart_rate_bpm"]').fill("72");
  await metricForm.getByRole("button", { name: "儲存量測" }).click();

  await openTab(page, "今天");
  await expect(todaySection.getByTestId("today-risk-alert-card")).toHaveCount(1);
  const recommendation = todaySection.getByTestId("today-action-recommendation-card");
  await expect(recommendation).toHaveCount(1);
  await expect(recommendation).toContainText("血壓訊號");
  const actionList = page.getByTestId("action-list");
  await expect(actionList.getByTestId("action-card")).toHaveCount(0);

  const acceptButton = recommendation.getByTestId("accept-recommendation-button");
  await expect(acceptButton).toHaveText("加入我的行動");
  await acceptButton.click();

  await expect(actionList.getByTestId("action-card")).toHaveCount(1);
  await expect(actionList.getByTestId("action-card")).toContainText(
    "查看：血壓訊號",
  );
  await expect(acceptButton).toHaveText("已加入行動");
  await expect(acceptButton).toBeDisabled();
  await acceptButton.evaluate((element) => (element as HTMLButtonElement).click());
  await page.waitForTimeout(100);
  await expect(actionList.getByTestId("action-card")).toHaveCount(1);

  await page.reload();
  const reloadedTodaySection = page.getByTestId("today-section");
  await expect(reloadedTodaySection.getByTestId("today-risk-alert-card")).toHaveCount(1);
  const reloadedRecommendation = reloadedTodaySection.getByTestId(
    "today-action-recommendation-card",
  );
  await expect(reloadedRecommendation).toHaveCount(1);
  await expect(
    reloadedRecommendation.getByTestId("accept-recommendation-button"),
  ).toHaveText("已加入行動");
  await expect(
    reloadedRecommendation.getByTestId("accept-recommendation-button"),
  ).toBeDisabled();
  await expect(page.getByTestId("action-list").getByTestId("action-card")).toHaveCount(1);
});

test("configured daily reminder is due, acknowledged, and reload-safe", async ({
  page,
}) => {
  const marker = Date.now();
  await register(page, `reminder-owner-${marker}@example.com`, "Reminder Owner");
  await page.getByTestId("person-card").first().click();

  await openTab(page, "行動");
  const actionForm = page.getByTestId("action-form");
  await actionForm.getByLabel("標題").fill("Drink water");
  await actionForm.getByRole("button", { name: "新增行動" }).click();

  const actionCard = page
    .getByTestId("action-list")
    .getByTestId("action-card")
    .filter({ hasText: "Drink water" });
  await expect(actionCard).toBeVisible();
  const reminderForm = actionCard.getByTestId("reminder-form");
  await reminderForm.getByLabel("提醒時間").fill("00:00");
  await reminderForm.getByLabel("時區").fill("UTC");
  await reminderForm.getByRole("button", { name: "儲存提醒" }).click();

  await openTab(page, "今天");
  const today = page.getByTestId("today-section");
  const dueCard = today
    .getByTestId("today-reminder-card")
    .filter({ hasText: "Drink water" });
  await expect(dueCard).toBeVisible();
  await expect(dueCard).toContainText("這是你為這個行動設定的提醒。");
  await dueCard.getByTestId("acknowledge-reminder-button").click();
  await expect(today.getByTestId("today-reminder-card")).toHaveCount(0);
  await expect(today.getByTestId("today-reminders-empty")).toBeVisible();
  await expect(actionCard).toContainText("狀態：待完成");

  await page.reload();
  const reloadedToday = page.getByTestId("today-section");
  await expect(reloadedToday.getByTestId("today-reminders-empty")).toBeVisible();
  await expect(reloadedToday.getByTestId("today-reminder-card")).toHaveCount(0);
  const reloadedActionCard = page
    .getByTestId("action-list")
    .getByTestId("action-card")
    .filter({ hasText: "Drink water" });
  await openTab(page, "行動");
  await expect(reloadedActionCard).toContainText("狀態：待完成");
  await expect(reloadedActionCard.getByTestId("reminder-form")).toBeVisible();
  await expect(
    reloadedActionCard.getByLabel("時區"),
  ).toHaveValue("UTC");
});

test("generic email reminder preference is explicit and reload-safe", async ({
  page,
}) => {
  const marker = Date.now();
  await register(page, `email-preference-owner-${marker}@example.com`, "Email Preference Owner");
  await page.getByTestId("person-card").first().click();
  await expect(page.getByTestId("today-actions-empty")).toHaveText(
    "沒有待完成或最近完成的行動。",
  );

  await openTab(page, "行動");
  const actionForm = page.getByTestId("action-form");
  await actionForm.getByLabel("標題").fill("Private reminder action");
  await actionForm.getByRole("button", { name: "新增行動" }).click();

  const actionCard = page
    .getByTestId("action-list")
    .getByTestId("action-card")
    .filter({ hasText: "Private reminder action" });
  const reminderForm = actionCard.getByTestId("reminder-form");
  await reminderForm.getByLabel("提醒時間").fill("00:00");
  await reminderForm.getByLabel("時區").fill("UTC");
  await reminderForm.getByRole("button", { name: "儲存提醒" }).click();

  const emailCheckbox = reminderForm.getByLabel("也用電子郵件提醒我");
  await expect(emailCheckbox).toBeEnabled();
  await expect(emailCheckbox).not.toBeChecked();
  await emailCheckbox.click();
  await expect(emailCheckbox).toBeChecked();

  await page.reload();
  const reloadedCard = page
    .getByTestId("action-list")
    .getByTestId("action-card")
    .filter({ hasText: "Private reminder action" });
  const reloadedCheckbox = reloadedCard
    .getByTestId("reminder-form")
    .getByLabel("也用電子郵件提醒我");
  await expect(reloadedCheckbox).toBeChecked();

  await reloadedCheckbox.click();
  await expect(reloadedCheckbox).not.toBeChecked();
  await page.reload();
  await expect(
    page
      .getByTestId("action-card")
      .filter({ hasText: "Private reminder action" })
      .getByLabel("也用電子郵件提醒我"),
  ).not.toBeChecked();
});
