import { expect, test, type Page } from "@playwright/test";
import { addPerson, openTab, shownDateTime } from "./home";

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
  return (await defaultPerson.getAttribute("data-person-id")) ?? "";
}

test("selected Person actions reload from the API and complete idempotently", async ({
  page,
}) => {
  const marker = Date.now();
  const email = `actions-owner-${marker}@example.com`;
  const defaultPersonId = await register(page, email, "Actions Owner");
  expect(defaultPersonId).not.toBe("");

  await page.getByTestId("person-card").first().click();
  await expect(page.getByTestId("selected-person-pill")).toBeVisible();

  await openTab(page, "行動");
  const actionList = page.getByTestId("action-list");
  await expect(actionList.getByTestId("action-empty-state")).toHaveText(
    "還沒有行動。",
  );

  const form = page.getByTestId("action-form");
  const dueAtLocal = "2026-08-01T18:30";
  await form.getByLabel("標題").fill("Evening walk");
  await form.getByLabel("說明").fill("Walk around the neighborhood");
  await form.getByLabel("期限").fill(dueAtLocal);
  await form.getByRole("button", { name: "新增行動" }).click();

  await expect(actionList.getByTestId("action-card")).toHaveCount(1);
  await expect(actionList.getByTestId("action-empty-state")).toHaveCount(0);
  let actionCard = actionList.getByTestId("action-card").first();
  await expect(actionCard).toContainText("Evening walk");
  await expect(actionCard).toContainText("Walk around the neighborhood");
  await expect(actionCard).toContainText("狀態：待完成");
  const actionId = (await actionCard.getAttribute("data-action-id")) ?? "";
  expect(actionId).not.toBe("");

  const apiAction = await page.evaluate(async (personId) => {
    const response = await fetch(`/api/v1/persons/${personId}/actions`, {
      credentials: "same-origin",
    });
    return (await response.json())[0] as {
      id: string;
      description: string;
      due_at: string;
    };
  }, defaultPersonId);
  expect(apiAction.id).toBe(actionId);
  expect(apiAction.description).toBe("Walk around the neighborhood");
  const expectedDueAt = await page.evaluate(
    (localDueAt) => new Date(localDueAt).toISOString().replace(".000Z", "Z"),
    dueAtLocal,
  );
  expect(apiAction.due_at).toBe(expectedDueAt);
  await expect(actionCard).toContainText(`期限 ${await shownDateTime(page, apiAction.due_at)}`);

  await page.reload();
  actionCard = page.getByTestId("action-card").first();
  await expect(actionCard).toHaveAttribute("data-action-id", actionId);
  await expect(actionCard).toContainText("Walk around the neighborhood");

  await actionCard.getByRole("button", { name: "完成這個行動" }).click();
  actionCard = page.getByTestId("action-card").first();
  await expect(actionCard).toHaveAttribute("data-action-status", "done");
  await expect(actionCard).toContainText("狀態：已完成");
  const firstCompletedAt = await actionCard.getAttribute("data-completed-at");
  expect(firstCompletedAt).toBeTruthy();

  await actionCard.getByRole("button", { name: "再完成一次" }).click();
  actionCard = page.getByTestId("action-card").first();
  await expect(actionCard).toHaveAttribute("data-completed-at", firstCompletedAt ?? "");

  await addPerson(page, "Other Person");
  const otherPerson = page.getByTestId("person-card").filter({ hasText: "Other Person" });
  await otherPerson.click();
  await expect(page.getByTestId("action-list").getByTestId("action-card")).toHaveCount(0);

  const storage = await page.evaluate(() => ({ ...localStorage }));
  const serializedStorage = JSON.stringify(storage);
  expect(Object.keys(storage).join(" ")).not.toMatch(/action/i);
  expect(serializedStorage).not.toContain(actionId);
  expect(serializedStorage).not.toContain("Evening walk");
  expect(serializedStorage).not.toContain(firstCompletedAt ?? "");
  expect(serializedStorage).not.toMatch(/"status"\s*:\s*"done"/);
});
