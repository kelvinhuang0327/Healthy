import { expect, test, type Page } from "@playwright/test";

const password = "Synthetic-Only-Password-42";

async function register(page: Page, email: string, displayName: string): Promise<string> {
  await page.goto("/");
  const form = page.getByTestId("register-form");
  await form.getByLabel("Email").fill(email);
  await form.getByLabel("Password").fill(password);
  await form.getByLabel("Your display name").fill(displayName);
  await page.getByRole("button", { name: "Register securely" }).click();
  await expect(page.getByText("Session active")).toBeVisible();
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
  await form.getByRole("button", { name: "Save metric" }).click();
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
  await expect(page.getByTestId("voided-empty-state")).toBeVisible();

  for (const [daysAgo, weight] of [[8, "70"], [6, "72"], [4, "74"]] as const) {
    await addWeight(page, daysAgo, weight);
  }
  await addWeight(page, 2, "40");

  const weightCard = page.locator('[data-analytics-metric="weight_kg"]');
  await page.goto(`/analytics?person_id=${personId}`);
  await expect(weightCard).toContainText("Latest: 40 kg");
  await expect(weightCard).toContainText("4 data point(s)");
  await expect(weightCard).not.toContainText("Increasing");

  await page.goto("/");
  const metricList = page.getByTestId("metric-list");
  const metricCards = metricList.getByTestId("metric-card");
  await expect(metricCards).toHaveCount(4);
  await expect(page.getByTestId("today-latest-metric")).toContainText("40 kg");
  await metricCards.filter({ hasText: "40 kg" }).getByTestId("void-metric-button").click();

  await expect(metricCards).toHaveCount(3);
  await expect(metricList).not.toContainText("40 kg");
  await expect(page.getByTestId("today-latest-metric")).toContainText("74 kg");
  const notice = page.getByTestId("void-notice");
  await expect(notice).toContainText("Voided 40 kg");
  await expect(notice.getByTestId("void-undo-button")).toBeFocused();
  const voided = page.getByTestId("voided-record");
  await expect(voided).toHaveCount(1);
  await expect(voided).toContainText("40 kg");

  // Undo right away, then void again.
  await notice.getByTestId("void-undo-button").click();
  await expect(metricCards).toHaveCount(4);
  await expect(notice).toHaveCount(0);
  await expect(page.getByTestId("voided-empty-state")).toBeVisible();
  await metricCards.filter({ hasText: "40 kg" }).getByTestId("void-metric-button").click();
  await expect(voided).toHaveCount(1);

  await page.goto(`/analytics?person_id=${personId}`);
  await expect(weightCard).toContainText("Latest: 74 kg");
  await expect(weightCard).toContainText("3 data point(s)");
  await expect(weightCard).toContainText("Increasing");
  await page.goto(`/history?person_id=${personId}`);
  await expect(page.getByTestId("history-item")).toHaveCount(3);

  // Later, the voided list is the way back.
  await page.goto("/");
  await expect(voided).toHaveCount(1);
  await voided.getByTestId("restore-record-button").click();
  await expect(page.getByTestId("voided-empty-state")).toBeVisible();
  await expect(metricCards).toHaveCount(4);
  await expect(page.getByTestId("today-latest-metric")).toContainText("40 kg");
  await page.goto(`/analytics?person_id=${personId}`);
  await expect(weightCard).toContainText("Latest: 40 kg");
  await expect(weightCard).toContainText("4 data point(s)");
  expect(consoleErrors).toEqual([]);
});

test("voided symptoms and imported rows stay voided after another import", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await register(page, `void-import-${Date.now()}@example.com`, "Void Import Owner");

  const symptomForm = page.getByTestId("symptom-form");
  await symptomForm.getByLabel("Symptom").fill("Mistyped symptom");
  await symptomForm
    .locator('input[name="occurred_at"]')
    .fill(await localInputDaysAgo(page, 1));
  await symptomForm.getByLabel("Severity (1-5)").fill("5");
  await symptomForm.getByRole("button", { name: "Save symptom" }).click();
  const symptomCards = page.getByTestId("symptom-list").getByTestId("symptom-card");
  await expect(symptomCards).toHaveCount(1);
  await symptomCards.getByTestId("void-symptom-button").click();
  await expect(symptomCards).toHaveCount(0);
  await expect(page.getByTestId("today-symptoms-empty")).toBeVisible();
  const voided = page.getByTestId("voided-record");
  await expect(voided).toContainText("Mistyped symptom, severity 5/5");

  const csv = [
    "recorded_at,weight_kg",
    "2026-08-01T08:00:00Z,70",
    "2026-08-02T08:00:00Z,190",
  ].join("\n");
  const importCsv = async () => {
    await page.getByTestId("metric-csv-text-input").fill(csv);
    await page.getByTestId("metric-csv-submit-button").click();
  };
  const summary = page.getByTestId("metric-csv-summary");
  const metricCards = page.getByTestId("metric-list").getByTestId("metric-card");
  await importCsv();
  await expect(summary).toContainText("2 imported");
  await expect(page.getByTestId("metric-csv-voided")).toHaveCount(0);
  await metricCards.filter({ hasText: "190 kg" }).getByTestId("void-metric-button").click();
  await expect(metricCards).toHaveCount(1);
  await expect(voided).toHaveCount(2);

  await importCsv();
  await expect(summary).toContainText("0 imported");
  await expect(summary).toContainText("1 duplicate/existing");
  await expect(page.getByTestId("metric-csv-voided")).toContainText(
    "1 skipped because you voided them",
  );
  await expect(metricCards).toHaveCount(1);
  await expect(voided).toHaveCount(2);

  const layout = await page.evaluate(() => {
    const width = document.documentElement.clientWidth;
    return {
      overflow: document.documentElement.scrollWidth - width,
      // Named in the failure message, so the cause is visible without a trace.
      tooWide: [...document.querySelectorAll("body *")]
        .filter((element) => element.getBoundingClientRect().right > width)
        .map(
          (element) =>
            `${element.tagName} ${element.getAttribute("data-testid") ?? element.getAttribute("name") ?? element.className}`,
        ),
    };
  });
  expect(layout).toEqual({ overflow: 0, tooWide: [] });

  await page
    .locator('[data-testid="voided-record"][data-record-collection="symptoms"]')
    .getByTestId("restore-record-button")
    .click();
  await expect(symptomCards).toHaveCount(1);
  await expect(symptomCards).toContainText("Mistyped symptom");
  await expect(voided).toHaveCount(1);
});
