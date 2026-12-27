import { expect, test } from "@playwright/test";
import { openTab } from "./home";

const password = "Synthetic-Only-Password-42";

test("authenticate, update current Person height, and reload it", async ({
  page,
}) => {
  const marker = Date.now();
  await page.goto("/");
  await page.getByTestId("register-form").getByLabel("電子郵件").fill(
    `height-${marker}@example.com`,
  );
  await page.getByTestId("register-form").getByLabel("密碼").fill(password);
  await page
    .getByTestId("register-form")
    .getByLabel("你的名稱")
    .fill("Height Browser Person");
  await page.getByRole("button", { name: "註冊" }).click();

  await openTab(page, "紀錄");
  const heightProfile = page.getByTestId("height-profile");
  await expect(heightProfile).toBeVisible();
  await expect(page.getByTestId("height-empty")).toHaveText(
    "還沒有身高紀錄。",
  );
  await heightProfile.getByLabel("身高（公分）").fill("173.25");
  await heightProfile.getByRole("button", { name: "儲存身高" }).click();
  await expect(page.getByTestId("height-value")).toHaveText(
    "目前身高：173.25 公分",
  );

  await page.reload();
  await expect(page.getByTestId("height-value")).toHaveText(
    "目前身高：173.25 公分",
  );
  await page.getByTestId("history-link").click();
  await expect(page.getByTestId("history-page")).toBeVisible();
  await page.getByRole("link", { name: "回到今天" }).click();
  await expect(page.getByTestId("height-value")).toHaveText(
    "目前身高：173.25 公分",
  );
  await expect(page.getByText("已登入")).toBeVisible();
});
