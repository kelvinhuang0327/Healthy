import { expect, test, type Page, type Route } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { addPerson, openTab } from "./home";

test("cross-page supplemental measurements preserve repeats, conflict hints and confirmed History", async ({ page }, testInfo) => {
  const fixture = process.env.HEALTHY_TEST_SUPPLEMENT_PDF_PATH;
  if (!fixture) {
    if (process.env.HEALTHY_REQUIRE_CI_OCR_FIXTURES === "true") {
      throw new Error("CI requires HEALTHY_TEST_SUPPLEMENT_PDF_PATH");
    }
    test.skip(true, "Provide the synthetic cross-page PDF and local OCR tools");
  }
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await register(page, `supplement-${Date.now()}@example.com`, "Synthetic Cross Page Owner");
  await page.getByTestId("person-card").first().click();
  await openTab(page, "資料");
  await page.getByTestId("reports-link").click();
  await page.getByTestId("report-file-input").setInputFiles(fixture as string);
  await page.getByTestId("report-upload-button").click();
  await expect(page.getByTestId("report-candidate-row")).toHaveCount(2, { timeout: 35_000 });
  const values = page.getByTestId("report-candidate-value");
  await expect(values.nth(0)).toHaveValue("95");
  await expect(values.nth(1)).toHaveValue("92");
  await expect(page.getByTestId("report-repeat-warning")).toContainText("不一樣");
  await expect(page.getByTestId("report-repeat-warning")).toContainText("所有列都保留");
  await expect(page.getByTestId("report-review-section")).toContainText("PDF 文字 第 1 頁第 3 行");
  await expect(page.getByTestId("report-review-section")).toContainText("掃描 PDF OCR 第 2 頁");
  await page.screenshot({ path: testInfo.outputPath("mobile-supplement-review.png"), fullPage: true });
  await values.nth(1).fill("95");
  await expect(page.getByTestId("report-repeat-warning")).toContainText("出現 2 次");
  await expect(page.getByTestId("report-candidate-row")).toHaveCount(2);
  await values.nth(1).fill("93.25");
  await page.getByTestId("report-review-save").click();
  await expect(page.getByTestId("report-intake-message")).toContainText("已儲存");
  await page.reload();
  await expect(values.nth(0)).toHaveValue("95");
  await expect(values.nth(1)).toHaveValue("93.25");
  await expect(page.getByTestId("report-repeat-warning")).toContainText("不一樣");
  await page.getByTestId("report-review-confirm").click();
  await expect(page.getByTestId("confirmed-health-report")).toContainText("95");
  await expect(page.getByTestId("confirmed-health-report")).toContainText("93.25");
  await page.getByTestId("confirmed-report-history-link").click();
  const history = page.getByTestId("history-item").filter({ hasText: "Synthetic Cross Page Lab" });
  await expect(history).toHaveCount(2);
  await expect(history.filter({ hasText: "93.25" })).toHaveCount(1);
  await expect(history.filter({ hasText: "95 mg/dL" })).toHaveCount(1);
  await page.reload();
  await expect(history).toHaveCount(2);
  const downloadPromise = page.waitForEvent("download");
  await page.getByTestId("summary-export-link").click();
  const download = await downloadPromise;
  const summary = await readFile((await download.path())!, "utf8");
  expect(summary).toContain("93.2500");
  expect(summary).toContain("95.0000");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

for (const scenario of [
  { variable: "HEALTHY_TEST_SCANNED_PDF_PATH", label: "掃描 PDF OCR" },
  { variable: "HEALTHY_TEST_MIXED_PDF_PATH", label: "PDF 文字和掃描 PDF OCR" },
  { variable: "HEALTHY_TEST_FALLBACK_PDF_PATH", label: "PDF 文字和掃描 PDF OCR" },
]) {
  test(`real ${scenario.label} (${scenario.variable}) requires correction and persists confirmation on mobile`, async ({ page }) => {
    test.setTimeout(60_000);
    const fixture = process.env[scenario.variable];
    if (!fixture) {
      if (process.env.HEALTHY_REQUIRE_CI_OCR_FIXTURES === "true") {
        throw new Error(`CI requires ${scenario.variable}`);
      }
      test.skip(true, `Provide ${scenario.variable} with a synthetic raster PDF and local OCR tools`);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await register(page, `ocr-${scenario.variable}-${Date.now()}@example.com`, "Synthetic OCR Owner");
    await page.getByTestId("person-card").first().click();
    await openTab(page, "資料");
    await page.getByTestId("reports-link").click();
    await page.getByTestId("report-file-input").setInputFiles(fixture as string);
    await page.getByTestId("report-upload-button").click();
    await expect(page.getByTestId("report-review-section")).toBeVisible({ timeout: 35_000 });
    await expect(page.getByTestId("report-review-section")).toContainText(scenario.label);
    await expect(page.getByTestId("report-review-warning")).toContainText("可能漏掉結果");
    await expect(page.getByTestId("report-review-section")).toContainText("掃描 PDF OCR 第 ");
    if (scenario.variable === "HEALTHY_TEST_FALLBACK_PDF_PATH") {
      await expect(page.getByTestId("report-reported-at")).toHaveValue("");
      await page.getByTestId("report-review-confirm").click();
      await expect(page.getByTestId("report-intake-error")).toContainText("報告日期");
      await expect(page.getByTestId("confirmed-health-report")).toHaveCount(0);
      await page.getByTestId("report-source-name").fill("Synthetic Reviewed Fallback Lab");
      await page.getByTestId("report-reported-at").fill("2026-10-01");
    }
    const firstValue = page.getByTestId("report-candidate-value").first();
    await firstValue.fill("93.25");
    await page.getByTestId("report-review-save").click();
    await expect(page.getByTestId("report-intake-message")).toContainText("已儲存");
    await page.reload();
    await expect(firstValue).toHaveValue("93.25");
    await page.getByTestId("report-review-confirm").click();
    await expect(page.getByTestId("confirmed-health-report")).toContainText("93.25");
    await page.reload();
    await expect(page.getByTestId("confirmed-health-report")).toContainText("93.25");
    if (scenario.variable === "HEALTHY_TEST_FALLBACK_PDF_PATH") {
      await expect(page.getByTestId("confirmed-health-report")).toContainText("Synthetic Reviewed Fallback Lab");
      await page.getByTestId("confirmed-report-history-link").click();
      await expect(page.getByTestId("history-item").filter({ hasText: "Synthetic Reviewed Fallback Lab" })).toContainText("93.25");
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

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

function responseGate<T>(body: T): {
  requested: Promise<void>;
  release: () => void;
  fulfill: (route: Route) => Promise<void>;
} {
  let markRequested!: () => void;
  let releaseResponse!: () => void;
  const requested = new Promise<void>((resolve) => {
    markRequested = resolve;
  });
  const released = new Promise<void>((resolve) => {
    releaseResponse = resolve;
  });
  return {
    requested,
    release: () => releaseResponse(),
    fulfill: async (route) => {
      markRequested();
      await released;
      await route.fulfill({ json: body });
    },
  };
}

function intakeFixture(
  personId: string,
  intakeId: string,
  sourceName: string,
  status: "pending_review" | "confirmed",
  reportId: string | null = null,
) {
  return {
    id: intakeId,
    person_id: personId,
    source_filename: `${sourceName}.pdf`,
    source_name: sourceName,
    file_sha256: `${intakeId}-sha256`,
    media_type: "application/pdf",
    extraction_method: "digital_pdf",
    parser_metadata: { parser: "synthetic-browser" },
    status,
    pending_review: status === "pending_review",
    reported_at: "2026-09-01T00:00:00Z",
    error_message: null,
    report_id: reportId,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: "2026-09-01T00:00:00Z",
    confirmed_at: status === "confirmed" ? "2026-09-02T00:00:00Z" : null,
  };
}

function intakeDetailFixture(
  personId: string,
  intakeId: string,
  sourceName: string,
  status: "pending_review" | "confirmed",
  reportId: string | null = null,
) {
  return {
    ...intakeFixture(personId, intakeId, sourceName, status, reportId),
    observations: [
      {
        id: `${intakeId}-observation`,
        intake_id: intakeId,
        ordinal: 0,
        code: "GLUCOSE",
        display_name: "Glucose",
        value_numeric: 92,
        value_text: null,
        unit: "mg/dL",
        reference_range: "65-99",
        observed_at: "2026-09-01T00:00:00Z",
        parser_provenance: "digital_pdf_text",
        parser_confidence: null,
        created_at: "2026-09-01T00:00:00Z",
        updated_at: "2026-09-01T00:00:00Z",
      },
    ],
  };
}

function healthReportFixture(
  personId: string,
  reportId: string,
  sourceName: string,
  observationName: string,
) {
  return {
    id: reportId,
    person_id: personId,
    schema_version: "healthy.health-report.v1",
    source_name: sourceName,
    reported_at: "2026-09-01T00:00:00Z",
    canonical_sha256: `${reportId}-sha256`,
    status: "confirmed",
    created_at: "2026-09-01T00:00:00Z",
    confirmed_at: "2026-09-02T00:00:00Z",
    observations: [
      {
        id: `${reportId}-observation`,
        report_id: reportId,
        person_id: personId,
        code: "GLUCOSE",
        display_name: observationName,
        value_numeric: 92,
        value_text: null,
        unit: "mg/dL",
        reference_range: "65-99",
        observed_at: "2026-09-01T00:00:00Z",
        created_at: "2026-09-01T00:00:00Z",
      },
    ],
  };
}

function routePath(route: Route): string {
  return new URL(route.request().url()).pathname;
}

function routePersonId(route: Route): string {
  return routePath(route).split("/")[4] ?? "";
}

function routeIntakeId(route: Route): string {
  return routePath(route).split("/")[6] ?? "";
}

async function prepareTwoReportPeople(page: Page): Promise<{
  primaryPersonId: string;
  secondaryPersonId: string;
}> {
  const marker = Date.now();
  await register(
    page,
    `report-isolation-${marker}@example.com`,
    "Primary Report Person",
  );

  const primaryPerson = page.getByTestId("person-card").first();
  await primaryPerson.click();
  const primaryPersonId = await primaryPerson.getAttribute("data-person-id");
  if (!primaryPersonId) {
    throw new Error("Primary synthetic Person id was not rendered.");
  }

  await addPerson(page, "Secondary Report Person");

  const secondaryPerson = page.getByTestId("person-card").filter({
    hasText: "Secondary Report Person",
  });
  await expect(secondaryPerson).toBeVisible();
  const secondaryPersonId = await secondaryPerson.getAttribute("data-person-id");
  if (!secondaryPersonId) {
    throw new Error("Secondary synthetic Person id was not rendered.");
  }
  return { primaryPersonId, secondaryPersonId };
}

async function openReportsForPerson(page: Page, personId: string): Promise<void> {
  await page.goto(`/reports?person_id=${encodeURIComponent(personId)}`);
  await expect(page.getByTestId("reports-page")).toBeVisible();
  await expect(page.getByTestId("reports-person-select")).toHaveValue(personId);
}

test("upload, review, persistence, and explicit canonical confirmation", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (
      message.type() === "error" &&
      !message.text().startsWith("Failed to load resource:")
    ) {
      consoleErrors.push(message.text());
    }
  });
  page.on("pageerror", (error) => {
    consoleErrors.push(error.message);
  });

  const marker = Date.now();
  await register(
    page,
    `report-file-owner-${marker}@example.com`,
    "Report File Owner",
  );
  await page.getByTestId("person-card").first().click();
  await openTab(page, "資料");
  await expect(page.getByTestId("reports-link")).toBeVisible();
  await page.getByTestId("reports-link").click();
  await expect(page.getByTestId("reports-page")).toBeVisible();

  await page.getByTestId("report-file-input").setInputFiles({
    name: "synthetic-lab.pdf",
    mimeType: "application/pdf",
    buffer: syntheticPdf([
      "Source: Synthetic Browser Lab",
      "Report Date: 2026-09-01",
      "Glucose: 92 mg/dL (65-99)",
    ]),
  });
  await page.getByTestId("report-upload-button").click();

  const pendingCard = page.locator(
    '[data-testid="report-intake-card"][data-intake-status="pending_review"]',
  );
  await expect(pendingCard).toBeVisible();
  await expect(page.getByTestId("report-review-section")).toBeVisible();
  await expect(page.getByTestId("report-review-warning")).toContainText(
    "草稿",
  );
  await expect(
    page.getByTestId("report-candidate-reference").first(),
  ).toHaveValue("65-99");

  await page.getByTestId("report-candidate-value").first().fill("91.25");
  await page.getByTestId("report-source-name").fill("Corrected Browser Lab");
  await page.getByTestId("report-review-save").click();
  await expect(page.getByTestId("report-intake-message")).toContainText(
    "已儲存",
  );

  await page.reload();
  await expect(page.getByTestId("report-review-section")).toBeVisible();
  await expect(page.getByTestId("report-candidate-value").first()).toHaveValue(
    "91.25",
  );
  await expect(page.getByTestId("report-source-name")).toHaveValue(
    "Corrected Browser Lab",
  );
  await expect(page.getByTestId("report-review-confirm")).toBeEnabled();

  await page.getByTestId("report-review-confirm").click();
  await expect(page.getByTestId("confirmed-health-report")).toBeVisible();
  await expect(page.getByTestId("confirmed-health-report")).toContainText(
    "healthy.health-report.v1",
  );
  await expect(page.getByTestId("confirmed-report-history-link")).toBeVisible();

  await page.reload();
  await expect(page.getByTestId("confirmed-health-report")).toBeVisible();
  await expect(page.getByTestId("confirmed-health-report")).toContainText(
    "Corrected Browser Lab",
  );
  await expect(page.getByTestId("confirmed-health-report")).toContainText(
    "91.25",
  );
  await expect(page.getByTestId("confirmed-health-report")).toContainText(
    "參考範圍 65-99",
  );
  expect(consoleErrors).toEqual([]);
});

test("a wrong confirmed report can be voided, stays voided on upload, and can be restored", async ({
  page,
}) => {
  await register(page, `report-void-${Date.now()}@example.com`, "Report Void Owner");
  const personId = await page.getByTestId("person-card").first().getAttribute("data-person-id");
  const historyUrl = `/history?person_id=${personId}`;
  const reportsUrl = `/reports?person_id=${personId}`;
  const upload = async () => {
    await page.getByTestId("report-file-input").setInputFiles({
      name: "wrong-lab.pdf",
      mimeType: "application/pdf",
      buffer: syntheticPdf([
        "Source: Synthetic Wrong Lab",
        "Report Date: 2026-09-01",
        "Glucose: 920 mg/dL (65-99)",
      ]),
    });
    await page.getByTestId("report-upload-button").click();
  };

  await page.goto(reportsUrl);
  await upload();
  await page.getByTestId("report-review-confirm").click();
  const report = page.getByTestId("confirmed-health-report");
  await expect(report).toContainText("健康歷程已包含這份報告");

  await page.getByTestId("void-report-button").click();
  await expect(report).toContainText("這份報告已作廢，不列入計算");
  await expect(report).toContainText("920");
  await expect(page.getByTestId("report-intake-message")).toContainText("報告已作廢");
  await expect(page.getByTestId("report-intake-card")).toContainText("已作廢");
  await expect(page.getByTestId("confirmed-report-history-link")).toHaveCount(0);

  // The file opens a new review, but the voided report itself stays voided.
  await upload();
  await expect(page.getByTestId("report-intake-message")).toContainText(
    "重新讀取檔案並開始重新審核",
  );
  await expect(page.getByTestId("report-intake-card")).toHaveCount(2);
  await page.getByTestId("abandon-re-review-button").click();
  await expect(page.getByTestId("report-intake-message")).toContainText("已放棄重新審核");
  await expect(page.getByTestId("report-intake-card")).toHaveCount(1);
  await expect(report).toContainText("這份報告已作廢，不列入計算");
  await page.goto(historyUrl);
  await expect(page.getByTestId("history-empty")).toBeVisible();
  await page.goto("/?tab=data");
  await expect(
    page.locator('[data-testid="voided-record"][data-record-collection="reports"]'),
  ).toContainText("Synthetic Wrong Lab");

  await page.goto(reportsUrl);
  await expect(report).toContainText("這份報告已作廢，不列入計算");
  await page.getByTestId("restore-report-button").click();
  await expect(report).toContainText("健康歷程已包含這份報告");
  await expect(report).toContainText("920");
  await page.goto(historyUrl);
  await expect(page.getByTestId("history-item")).toHaveCount(1);
});

test("a voided report is reviewed again, replaces the old one, and is counted once", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await register(page, `report-again-${Date.now()}@example.com`, "Report Again Owner");
  const personId = await page.getByTestId("person-card").first().getAttribute("data-person-id");
  await page.goto(`/reports?person_id=${personId}`);
  await page.getByTestId("report-file-input").setInputFiles({
    name: "misread-lab.pdf",
    mimeType: "application/pdf",
    buffer: syntheticPdf([
      "Source: Synthetic Misread Lab",
      "Report Date: 2026-09-01",
      "Glucose: 920 mg/dL (65-99)",
    ]),
  });
  await page.getByTestId("report-upload-button").click();
  await page.getByTestId("report-review-confirm").click();
  const report = page.getByTestId("confirmed-health-report");
  await expect(report).toContainText("健康歷程已包含這份報告");
  await expect(page.getByTestId("start-re-review-button")).toHaveCount(0);
  await page.getByTestId("void-report-button").click();
  await expect(report).toContainText("這份報告已作廢，不列入計算");

  // The list of voided records leads to the same report.
  await page.goto("/?tab=data");
  await page.getByTestId("re-review-link").click();
  await expect(report).toContainText("原始檔案不會保存");
  await page.getByTestId("start-re-review-button").click();
  await expect(page.getByTestId("report-intake-message")).toContainText("已開始重新審核");
  await expect(page.getByTestId("re-review-note")).toBeVisible();
  const cards = page.getByTestId("report-intake-card");
  await expect(cards).toHaveCount(2);
  const value = page.getByTestId("report-candidate-value");
  await expect(value).toHaveValue("920");
  await value.fill("92");
  await page.getByTestId("report-review-save").click();
  await expect(page.getByTestId("report-intake-message")).toContainText("已儲存");

  // Going back to the voided report finds the review in progress instead of a second one.
  await page.getByTestId("previous-review-button").click();
  await expect(report).toContainText("920");
  await expect(page.getByTestId("start-re-review-button")).toHaveCount(0);
  await page.getByTestId("next-review-button").click();
  await expect(value).toHaveValue("92");
  await page.getByTestId("report-review-confirm").click();
  await expect(report).toContainText("健康歷程已包含這份報告");
  await expect(report).toContainText("Glucose：92 mg/dL");

  // The old report cannot come back beside the new one.
  await page.getByTestId("previous-review-button").click();
  await expect(report).toContainText("這份報告已作廢，不列入計算");
  await page.getByTestId("restore-report-button").click();
  await expect(page.getByTestId("report-intake-error")).toContainText(
    "同一個檔案已經有新的有效報告",
  );
  await expect(report).toContainText("這份報告已作廢，不列入計算");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  ).toBe(true);

  await page.goto(`/history?person_id=${personId}`);
  const history = page.getByTestId("history-item");
  await expect(history).toHaveCount(1);
  await expect(history).toContainText("92 mg/dL");
  await expect(history).not.toContainText("920");
});

test("report navigation stays isolated to the selected Person", async ({
  page,
}) => {
  const marker = Date.now();
  await register(
    page,
    `report-person-scope-${marker}@example.com`,
    "Primary Report Person",
  );

  const primaryPerson = page.getByTestId("person-card").first();
  await primaryPerson.click();
  const primaryPersonId = await primaryPerson.getAttribute("data-person-id");
  expect(primaryPersonId).not.toBeNull();

  await addPerson(page, "Other Report Person");

  const otherPerson = page.getByTestId("person-card").filter({
    hasText: "Other Report Person",
  });
  await expect(otherPerson).toBeVisible();
  await otherPerson.click();
  const otherPersonId = await otherPerson.getAttribute("data-person-id");
  expect(otherPersonId).not.toBeNull();

  const reportsLink = page.getByTestId("reports-link");
  const expectedReportsPath = `/reports?person_id=${encodeURIComponent(otherPersonId as string)}`;
  await expect(reportsLink).toHaveAttribute("href", expectedReportsPath);
  await openTab(page, "資料");
  await reportsLink.click();
  await expect(page).toHaveURL(new RegExp(`${expectedReportsPath.replace("?", "\\?")}$`));
  await expect(page.getByTestId("reports-person-select")).toHaveValue(otherPersonId as string);
  await expect(page.getByTestId("report-intake-empty")).toBeVisible();

  await page.getByTestId("report-file-input").setInputFiles({
    name: "other-person-report.pdf",
    mimeType: "application/pdf",
    buffer: syntheticPdf([
      "Source: Isolated Report Lab",
      `Report Date: ${new Date().toISOString().slice(0, 10)}`,
      "Glucose: 88 mg/dL (65-99)",
    ]),
  });
  await page.getByTestId("report-upload-button").click();
  await expect(
    page.locator('[data-testid="report-intake-card"][data-intake-status="pending_review"]'),
  ).toBeVisible();
  await page.getByTestId("report-review-save").click();
  await page.getByTestId("report-review-confirm").click();
  await expect(page.getByTestId("confirmed-health-report")).toBeVisible();

  await page.getByTestId("reports-person-select").selectOption(primaryPersonId as string);
  await expect(page.getByTestId("reports-person-select")).toHaveValue(primaryPersonId as string);
  await expect(page.getByTestId("report-intake-empty")).toBeVisible();
  await expect(page.getByTestId("confirmed-health-report")).toHaveCount(0);

  await page.getByTestId("reports-person-select").selectOption(otherPersonId as string);
  await expect(page.getByTestId("reports-person-select")).toHaveValue(otherPersonId as string);
  await expect(page.getByTestId("confirmed-health-report")).toBeVisible();
});

test("ignores a late confirmed-report detail after switching Person", async ({
  page,
}) => {
  const { primaryPersonId, secondaryPersonId } =
    await prepareTwoReportPeople(page);
  const primaryIntake = intakeFixture(
    primaryPersonId,
    "intake-late-a",
    "Person A confirmed report",
    "confirmed",
    "report-late-a",
  );
  const secondaryIntake = intakeFixture(
    secondaryPersonId,
    "intake-late-b",
    "Person B confirmed report",
    "confirmed",
    "report-late-b",
  );
  const primaryDetail = intakeDetailFixture(
    primaryPersonId,
    "intake-late-a",
    "Person A confirmed report",
    "confirmed",
    "report-late-a",
  );
  const secondaryDetail = intakeDetailFixture(
    secondaryPersonId,
    "intake-late-b",
    "Person B confirmed report",
    "confirmed",
    "report-late-b",
  );
  const primaryReport = healthReportFixture(
    primaryPersonId,
    "report-late-a",
    "Person A confirmed report",
    "Person A glucose marker",
  );
  const secondaryReport = healthReportFixture(
    secondaryPersonId,
    "report-late-b",
    "Person B confirmed report",
    "Person B glucose marker",
  );
  const primaryReportGate = responseGate(primaryReport);

  await page.route("**/api/v1/persons/*/report-intakes", async (route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    await route.fulfill({
      json:
        routePersonId(route) === primaryPersonId
          ? [primaryIntake]
          : [secondaryIntake],
    });
  });
  await page.route("**/api/v1/persons/*/report-intakes/*", async (route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    const intakeId = routeIntakeId(route);
    if (intakeId === "intake-late-a") {
      await route.fulfill({ json: primaryDetail });
      return;
    }
    if (intakeId === "intake-late-b") {
      await route.fulfill({ json: secondaryDetail });
      return;
    }
    await route.fallback();
  });
  await page.route("**/api/v1/persons/*/reports/*", async (route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    if (routePath(route).endsWith("/reports/report-late-a")) {
      await primaryReportGate.fulfill(route);
      return;
    }
    if (routePath(route).endsWith("/reports/report-late-b")) {
      await route.fulfill({ json: secondaryReport });
      return;
    }
    await route.fallback();
  });

  await openReportsForPerson(page, primaryPersonId);
  await primaryReportGate.requested;

  await page
    .getByTestId("reports-person-select")
    .selectOption(secondaryPersonId);
  const confirmedCard = page.getByTestId("confirmed-health-report");
  await expect(confirmedCard).toContainText("Person B confirmed report");
  await expect(confirmedCard).toContainText("Person B glucose marker");

  primaryReportGate.release();
  await expect(confirmedCard).toContainText("Person B glucose marker");
  await expect(confirmedCard).not.toContainText("Person A glucose marker");
});

test("ignores an upload response after switching Person", async ({ page }) => {
  const { primaryPersonId, secondaryPersonId } =
    await prepareTwoReportPeople(page);
  const uploadedIntake = intakeDetailFixture(
    primaryPersonId,
    "intake-upload-a",
    "Person A uploaded report",
    "pending_review",
  );
  const uploadGate = responseGate(uploadedIntake);
  let uploadRequests = 0;

  await page.route("**/api/v1/persons/*/report-intakes", async (route) => {
    const method = route.request().method();
    if (method === "GET") {
      await route.fulfill({ json: [] });
      return;
    }
    if (method === "POST" && routePersonId(route) === primaryPersonId) {
      uploadRequests += 1;
      await uploadGate.fulfill(route);
      return;
    }
    await route.fallback();
  });
  await page.route("**/api/v1/persons/*/report-intakes/*", async (route) => {
    if (
      route.request().method() === "GET" &&
      routeIntakeId(route) === "intake-upload-a"
    ) {
      await route.fulfill({ json: uploadedIntake });
      return;
    }
    await route.fallback();
  });

  await openReportsForPerson(page, primaryPersonId);
  await expect(page.getByTestId("report-intake-empty")).toBeVisible();
  await page.getByTestId("report-file-input").setInputFiles({
    name: "late-upload.pdf",
    mimeType: "application/pdf",
    buffer: syntheticPdf(["Source: Person A", "Glucose: 92 mg/dL"]),
  });
  await page.getByTestId("report-upload-button").click();
  await uploadGate.requested;

  await page
    .getByTestId("reports-person-select")
    .selectOption(secondaryPersonId);
  await expect(page.getByTestId("reports-person-select")).toHaveValue(
    secondaryPersonId,
  );
  await expect(page.getByTestId("report-intake-empty")).toBeVisible();

  uploadGate.release();
  await expect(page.getByTestId("report-intake-empty")).toBeVisible();
  await expect(page.getByTestId("report-intake-card")).toHaveCount(0);
  await expect(page.getByTestId("report-review-section")).toHaveCount(0);
  expect(uploadRequests).toBe(1);
});

test("ignores a late save response after switching intake", async ({ page }) => {
  const { primaryPersonId } = await prepareTwoReportPeople(page);
  const primaryA = intakeDetailFixture(
    primaryPersonId,
    "intake-save-a",
    "Person A save target",
    "pending_review",
  );
  const primaryB = intakeDetailFixture(
    primaryPersonId,
    "intake-save-b",
    "Person B save target",
    "pending_review",
  );
  const saveGate = responseGate(primaryA);
  let saveRequests = 0;

  await page.route("**/api/v1/persons/*/report-intakes", async (route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    await route.fulfill({
      json:
        routePersonId(route) === primaryPersonId
          ? [primaryA, primaryB]
          : [],
    });
  });
  await page.route("**/api/v1/persons/*/report-intakes/*", async (route) => {
    const method = route.request().method();
    const intakeId = routeIntakeId(route);
    if (method === "GET" && intakeId === "intake-save-a") {
      await route.fulfill({ json: primaryA });
      return;
    }
    if (method === "GET" && intakeId === "intake-save-b") {
      await route.fulfill({ json: primaryB });
      return;
    }
    if (
      method === "PATCH" &&
      routePersonId(route) === primaryPersonId &&
      intakeId === "intake-save-a"
    ) {
      saveRequests += 1;
      await saveGate.fulfill(route);
      return;
    }
    await route.fallback();
  });

  await openReportsForPerson(page, primaryPersonId);
  await expect(page.getByTestId("report-source-name")).toHaveValue(
    "Person A save target",
  );
  await page.getByTestId("report-review-save").click();
  await saveGate.requested;

  const secondaryIntakeCard = page.locator(
    '[data-testid="report-intake-card"][data-intake-id="intake-save-b"]',
  );
  await secondaryIntakeCard.getByRole("button").click();
  await expect(page.getByTestId("report-source-name")).toHaveValue(
    "Person B save target",
  );
  await expect(secondaryIntakeCard.getByRole("button")).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  saveGate.release();
  await expect(page.getByTestId("report-source-name")).toHaveValue(
    "Person B save target",
  );
  await expect(secondaryIntakeCard.getByRole("button")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByTestId("report-intake-message")).toHaveCount(0);
  expect(saveRequests).toBe(1);
});

test("does not target an old review while a new Person intake loads", async ({
  page,
}) => {
  const { primaryPersonId, secondaryPersonId } =
    await prepareTwoReportPeople(page);
  const primaryIntake = intakeFixture(
    primaryPersonId,
    "intake-confirm-a",
    "Person A confirm target",
    "pending_review",
  );
  const primaryDetail = intakeDetailFixture(
    primaryPersonId,
    "intake-confirm-a",
    "Person A confirm target",
    "pending_review",
  );
  const confirmedDetail = intakeDetailFixture(
    primaryPersonId,
    "intake-confirm-a",
    "Person A confirmed stale response",
    "confirmed",
    "report-confirm-a",
  );
  const confirmGate = responseGate(confirmedDetail);
  const secondaryIntakesGate = responseGate([]);
  let confirmRequests = 0;

  await page.route("**/api/v1/persons/*/report-intakes", async (route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    if (routePersonId(route) === secondaryPersonId) {
      await secondaryIntakesGate.fulfill(route);
      return;
    }
    await route.fulfill({ json: [primaryIntake] });
  });
  await page.route("**/api/v1/persons/*/report-intakes/*", async (route) => {
    if (
      route.request().method() === "GET" &&
      routeIntakeId(route) === "intake-confirm-a"
    ) {
      await route.fulfill({ json: primaryDetail });
      return;
    }
    await route.fallback();
  });
  await page.route(
    "**/api/v1/persons/*/report-intakes/*/confirm",
    async (route) => {
      if (
        route.request().method() === "POST" &&
        routePersonId(route) === primaryPersonId &&
        routeIntakeId(route) === "intake-confirm-a"
      ) {
        confirmRequests += 1;
        await confirmGate.fulfill(route);
        return;
      }
      await route.fallback();
    },
  );

  await openReportsForPerson(page, primaryPersonId);
  await expect(page.getByTestId("report-source-name")).toHaveValue(
    "Person A confirm target",
  );
  await page.getByTestId("report-review-confirm").click();
  await confirmGate.requested;

  await page
    .getByTestId("reports-person-select")
    .selectOption(secondaryPersonId);
  await secondaryIntakesGate.requested;
  await expect(page.getByTestId("report-review-section")).toHaveCount(0);
  await expect(page.getByTestId("report-review-confirm")).toHaveCount(0);

  confirmGate.release();
  await expect(page.getByTestId("report-review-section")).toHaveCount(0);
  await expect(page.getByTestId("confirmed-health-report")).toHaveCount(0);
  await expect(page.getByTestId("report-intake-card")).toHaveCount(0);

  secondaryIntakesGate.release();
  await expect(page.getByTestId("report-intake-empty")).toBeVisible();
  await expect(page.getByTestId("report-review-section")).toHaveCount(0);
  await expect(page.getByTestId("confirmed-health-report")).toHaveCount(0);
  expect(confirmRequests).toBe(1);
});
