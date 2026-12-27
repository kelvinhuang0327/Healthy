import { expect, test, type Page } from "@playwright/test";
import { addPerson, openTab, sidewaysScroll } from "./home";

const password = "Synthetic-Only-Password-42";
const tabs = [
  { name: "今天", id: "today", shows: "today-section" },
  { name: "紀錄", id: "records", shows: "metric-form" },
  { name: "行動", id: "actions", shows: "action-form" },
  { name: "資料", id: "data", shows: "metric-csv-import-card" },
] as const;

async function register(page: Page, displayName: string): Promise<string> {
  await page.goto("/");
  const form = page.getByTestId("register-form");
  await form.getByLabel("電子郵件").fill(`tabs-${crypto.randomUUID()}@example.com`);
  await form.getByLabel("密碼").fill(password);
  await form.getByLabel("你的名稱").fill(displayName);
  await form.getByRole("button", { name: "註冊" }).click();
  await expect(page.getByTestId("today-section")).toBeVisible();
  return (await page.getByTestId("person-card").first().getAttribute("data-person-id")) ?? "";
}

async function send(page: Page, method: string, path: string, body: unknown): Promise<void> {
  const status = await page.evaluate(
    async ([requestMethod, requestPath, payload]) => {
      const csrf = document.cookie
        .split("; ")
        .find((cookie) => cookie.startsWith("healthy_csrf="))
        ?.slice("healthy_csrf=".length);
      const response = await fetch(`/api/v1${requestPath}`, {
        method: requestMethod,
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": decodeURIComponent(csrf ?? ""),
        },
        body: payload,
      });
      return response.status;
    },
    [method, path, JSON.stringify(body)] as const,
  );
  expect(status, path).toBeLessThan(300);
}

async function expectOnlyTab(page: Page, open: (typeof tabs)[number]): Promise<void> {
  await expect(page.getByTestId(open.shows)).toBeVisible();
  for (const tab of tabs) {
    const selected = tab.id === open.id;
    await expect(page.getByTestId(`tab-${tab.id}`)).toHaveAttribute(
      "aria-selected",
      String(selected),
    );
    await expect(page.getByTestId(`panel-${tab.id}`)).toBeVisible({ visible: selected });
  }
}

test("each tab opens from its address and survives reload, Back and a person change", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource:")) {
      errors.push(message.text());
    }
  });
  page.on("pageerror", (error) => errors.push(error.message));

  await register(page, "分頁人物");
  // Today is the first thing after signing in.
  await expectOnlyTab(page, tabs[0]);
  await addPerson(page, "另一位人物", "child");
  await expect(page.getByTestId("person-card")).toHaveCount(2);

  for (const tab of tabs) {
    await page.goto(`/?tab=${tab.id}`);
    await expectOnlyTab(page, tab);
    await page.reload();
    await expectOnlyTab(page, tab);
    await page.getByTestId("person-card").filter({ hasText: "另一位人物" }).click();
    await expect(page.getByTestId("person-card").nth(1)).toHaveAttribute("aria-pressed", "true");
    await expectOnlyTab(page, tab);
    await expect(page).toHaveURL(new RegExp(`/\\?tab=${tab.id}$`));
  }

  await page.goto("/");
  await expectOnlyTab(page, tabs[0]);
  for (const tab of tabs.slice(1)) {
    await openTab(page, tab.name);
    await expectOnlyTab(page, tab);
  }
  for (const tab of [tabs[2], tabs[1], tabs[0]]) {
    await page.goBack();
    await expectOnlyTab(page, tab);
  }
  await page.goForward();
  await expectOnlyTab(page, tabs[1]);

  // An address with an unknown tab opens Today instead of an empty page.
  await page.goto("/?tab=unknown");
  await expectOnlyTab(page, tabs[0]);
  expect(errors).toEqual([]);
});

test("tabs work from the keyboard and keep what was typed", async ({ page }) => {
  await register(page, "鍵盤人物");
  const list = page.getByRole("tablist", { name: "首頁分頁" });
  await expect(list.getByRole("tab")).toHaveCount(4);
  await page.getByRole("tab", { name: "今天" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "紀錄" })).toBeFocused();
  await expect(page.getByTestId("today-section")).toBeVisible();
  await page.keyboard.press("Enter");
  await expectOnlyTab(page, tabs[1]);
  await expect(page.getByRole("tabpanel", { name: "紀錄" })).toBeVisible();
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "資料" })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "今天" })).toBeFocused();
  await page.keyboard.press("Space");
  await expectOnlyTab(page, tabs[0]);

  // One press from Today reaches the form, with the cursor in it.
  await page.getByRole("button", { name: "記錄症狀" }).click();
  const symptom = page.getByTestId("symptom-form").getByLabel("症狀");
  await expect(symptom).toBeFocused();
  await symptom.fill("還沒儲存的症狀");
  await openTab(page, "行動");
  await openTab(page, "今天");
  await page.getByRole("button", { name: "記錄量測" }).click();
  await expect(page.getByTestId("metric-form").getByLabel("量測時間")).toBeFocused();
  await expect(symptom).toHaveValue("還沒儲存的症狀");
});

test("the page loads each record list once and tabs send no request", async ({ page }) => {
  const personId = await register(page, "請求人物");
  await send(page, "POST", `/persons/${personId}/actions`, { title: "散步" });
  const requests: string[] = [];
  page.on("request", (request) => {
    const { pathname } = new URL(request.url());
    if (pathname.startsWith("/api/v1/")) {
      requests.push(pathname.replace(/[0-9a-f-]{36}/g, "*"));
    }
  });
  await page.goto("/");
  await expect(page.getByTestId("today-updated")).toBeVisible();
  for (const tab of [...tabs].reverse()) {
    await openTab(page, tab.name);
  }
  await page.waitForLoadState("networkidle");
  expect(requests.sort()).toEqual([
    "/api/v1/notification-capabilities",
    "/api/v1/persons",
    "/api/v1/persons/*/action-recommendations",
    "/api/v1/persons/*/actions",
    "/api/v1/persons/*/actions/*/reminder",
    "/api/v1/persons/*/assistant/today",
    "/api/v1/persons/*/health-score",
    "/api/v1/persons/*/metrics",
    "/api/v1/persons/*/reminders/due",
    "/api/v1/persons/*/risk-alerts",
    "/api/v1/persons/*/symptoms",
    "/api/v1/persons/*/voided-records",
    "/api/v1/session",
  ]);
});

test("an API error is shown in Chinese", async ({ page }) => {
  await page.goto("/");
  const form = page.getByTestId("login-form");
  await form.getByLabel("電子郵件").fill(`missing-${crypto.randomUUID()}@example.com`);
  await form.getByLabel("密碼").fill(password);
  await form.getByRole("button", { name: "登入" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "電子郵件或密碼不正確。" })).toBeVisible();
});

test("a filled home page never scrolls sideways at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  const personId = await register(page, "Person".repeat(20));
  const base = `/persons/${personId}`;
  const now = new Date().toISOString();
  await send(page, "PATCH", `${base}/profile`, { height_cm: 170 });
  await send(page, "POST", `${base}/metrics`, {
    recorded_at: now,
    systolic_bp_mm_hg: 145,
    diastolic_bp_mm_hg: 95,
    heart_rate_bpm: 72,
    steps: 8000,
    weight_kg: 90,
    blood_glucose_mg_dl: 130.55,
    sleep_hours: 6.25,
    note: "LongUnbrokenNote".repeat(12),
  });
  await send(page, "POST", `${base}/symptoms`, {
    symptom: "LongSymptomName".repeat(8),
    occurred_at: now,
    severity: 3,
    duration_minutes: 45,
  });
  await send(page, "POST", `${base}/actions`, { title: "LongActionTitle".repeat(12), due_at: now });
  for (const tab of tabs) {
    await page.goto(`/?tab=${tab.id}`);
    await expectOnlyTab(page, tab);
    await expect(page.getByTestId("person-data-loading")).toHaveCount(0);
    if (tab.id === "records") {
      await page.getByTestId("edit-metric-button").click();
      await page.getByTestId("edit-symptom-button").click();
    }
    expect(await sidewaysScroll(page), tab.name).toEqual({ overflow: 0, tooWide: [] });
  }
});
