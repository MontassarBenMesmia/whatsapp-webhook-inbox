import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const expected = {
  "Wrong order": ["Read", "Delivered"],
  "Same ID": ["Read", "Sent"],
  "Sent twice": ["1 message stored", "1 message stored"],
  Forged: ["Nothing stored", "Nothing stored"],
  Crash: ["Delivered", "Sent"],
};

for (const [name, [service, idOnly]] of Object.entries(expected)) {
  test(`${name}: a live run matches the recorded result`, async ({ page }) => {
    await page.goto("/");
    await page.getByRole("radio", { name }).check();
    const states = page.locator(".state");
    await expect(states).toHaveText([service!, idOnly!]);
    await page.getByRole("button", { name: "Run it now" }).click();
    await expect(page.getByRole("status")).toHaveText("This result just came from the running service.");
    await expect(states).toHaveText([service!, idOnly!]);
  });
}

test("the picker works from the keyboard", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Wrong order" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("radio", { name: "Same ID" })).toBeChecked();
});

test("a failed run says what to do", async ({ page }) => {
  await page.route("**/api/scenarios/*", (route) => route.fulfill({ status: 503 }));
  await page.goto("/");
  await page.getByRole("button", { name: "Run it now" }).click();
  await expect(page.getByRole("status")).toContainText("Check that the database is running");
  await expect(page.getByRole("button", { name: "Run it now" })).toBeEnabled();
});

test("without the service, the page shows recorded runs and no run button", async ({ page }) => {
  await page.route("**/ready", (route) => route.fulfill({ status: 404 }));
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Recorded from the running service");
  await expect(page.getByRole("button")).toHaveCount(0);
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`no accessibility violations in ${colorScheme} mode`, async ({ page }) => {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await page.goto("/");
    for (const name of Object.keys(expected)) {
      await page.getByRole("radio", { name }).check();
      expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    }
  });
}

for (const width of [320, 375, 768, 1440]) {
  test(`nothing overflows at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    for (const name of Object.keys(expected)) {
      await page.getByRole("radio", { name }).check();
      const extra = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(extra).toBeLessThanOrEqual(0);
    }
  });
}

test("the page loads without console errors or blocked resources", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  page.on("pageerror", (e) => problems.push(e.message));
  await page.goto("/", { waitUntil: "networkidle" });
  expect(problems).toEqual([]);
});
