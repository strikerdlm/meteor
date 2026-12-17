import { test, expect } from "@playwright/test";

test("predict, inspect, preview, reserve and cancel", async ({ page }) => {
  const faults: string[] = [];
  page.on("pageerror", (e) => faults.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") faults.push(m.text());
  });
  await page.goto("/");
  await expect(page).toHaveTitle("Meteor · Ground station");
  await expect(page.locator("h1")).toHaveText("METEOR-M 2-3");
  await expect(page.locator(".pass-row")).toHaveCount(5);
  await expect(page.locator(".craft")).toBeVisible();
  const path = page.locator(".track path").first();
  await expect(path).toHaveAttribute("d", /^M/);
  const before = await path.getAttribute("d");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Zoom in").click();
  await expect(path).not.toHaveAttribute("d", before!);
  await button("Recenter").click();
  await expect(path).toHaveAttribute("d", before!);
  await button("Pass details").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("57166");
  await dialog.getByRole("slider").press("Home");
  await expect(dialog).toContainText("+2680 Hz");
  const file = page.waitForEvent("download");
  await button("Export CSV").click();
  expect((await file).suggestedFilename()).toMatch(/^57166-\d+\.csv$/);
  await dialog.getByRole("button", { name: "Schedule capture" }).click();
  await dialog.getByRole("combobox").selectOption("backup");
  await expect(dialog).toContainText("137.100 MHz");
  await dialog.locator("summary").click();
  await expect(dialog.locator("pre")).toContainText("--finish_processing");
  await button("Confirm capture").click();
  await expect(page.locator(".job")).toContainText("queued");
  await page.locator(".job").click();
  await button("Cancel job").click();
  await button("Confirm cancellation").click();
  await expect(page.locator(".job")).toHaveCount(0);
  await button("Recordings").click();
  await button("Decode file").click();
  await expect(dialog).toContainText("weather.cadu");
  await button("Start decode").click();
  await expect(page.locator(".job")).toContainText("weather.cadu");
  expect(faults).toEqual([]);
});

test("filters, settings and responsive layout", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.locator(".pass-row")).toHaveCount(5);
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Filters").click();
  await page.getByLabel("Antenna and targets").selectOption("hrpt");
  await button("Apply filters").click();
  await expect(page.locator("h1")).toHaveText(/^METOP-/);
  await button("Station settings").click();
  await page.getByLabel("Station name").fill("Site 02");
  await button("Save station").click();
  await page.reload();
  await expect(button("Station settings")).toContainText("Site 02");
  await expect(page.locator(".pass-row").first()).toContainText("METOP-");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
  await button("Filters").click();
  await page.getByLabel("Minimum peak").fill("90");
  await button("Apply filters").click();
  await expect(page.locator("h1")).toHaveText("No passes");
});
