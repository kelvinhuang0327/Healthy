import { expect, type Page } from "@playwright/test";

type HomeTab = "今天" | "紀錄" | "行動" | "資料";

export async function openTab(page: Page, name: HomeTab): Promise<void> {
  const tab = page.getByRole("tab", { name, exact: true });
  await tab.click();
  await expect(tab).toHaveAttribute("aria-selected", "true");
}

export async function addPerson(
  page: Page,
  name: string,
  relationship: "family" | "child" = "family",
): Promise<void> {
  const form = page.getByTestId("person-form");
  if (!(await form.isVisible())) {
    await page.getByTestId("add-person-toggle").click();
  }
  await form.getByLabel("成員名稱").fill(name);
  await form.getByLabel("關係").selectOption(relationship);
  await form.getByRole("button", { name: "建立成員" }).click();
}

// How the app writes a time, worked out in the browser so its timezone applies.
export function shownDateTime(page: Page, value: string): Promise<string> {
  return page.evaluate(
    (instant) =>
      new Date(instant).toLocaleString("zh-TW", {
        year: "numeric",
        month: "numeric",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      }),
    value,
  );
}

// Elements that reach past the right edge are named, so a failure shows its cause.
export function sidewaysScroll(page: Page): Promise<{ overflow: number; tooWide: string[] }> {
  return page.evaluate(() => {
    const width = document.documentElement.clientWidth;
    return {
      overflow: document.documentElement.scrollWidth - width,
      tooWide: [...document.querySelectorAll("body *")]
        .filter((element) => element.getBoundingClientRect().right > width)
        .map(
          (element) =>
            `${element.tagName} ${element.getAttribute("data-testid") ?? element.getAttribute("name") ?? element.className}`,
        ),
    };
  });
}
