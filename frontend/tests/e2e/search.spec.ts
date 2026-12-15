import { expect, test, type Page } from "@playwright/test";

import { files } from "../sample";

// Replaces whatever catalogue was built into out/, so the tests never depend on it.
test.beforeEach(async ({ page }) => {
  await page.route("**/data/*", (route) => {
    const name = new URL(route.request().url()).pathname.replace("/data/", "");
    return name in files ? route.fulfill({ json: files[name] }) : route.fulfill({ status: 404 });
  });
});

async function expectNoSidewaysScrolling(page: Page) {
  const overflows = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflows).toBe(false);
}

test("search, share, go back and change the search", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Women" }).check();
  await page.getByRole("group", { name: "Lens width" }).getByLabel("Range").check();
  await page.getByLabel("Minimum in mm").fill("50");
  await page.getByLabel("Maximum in mm").fill("54");
  await page.getByRole("group", { name: "Bridge width" }).getByLabel("Size in mm").fill("18");
  await expectNoSidewaysScrolling(page);
  await page.getByRole("button", { name: "Find glasses" }).click();

  await expect(page).toHaveURL("/results?gender=women&lens=50-54&bridge=18");
  await expect(page).toHaveTitle("Search results | Glasses Finder");
  await expect(page.getByText("2 matches")).toBeVisible();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(["Acme Middle", "Acme Near"]);
  await expectNoSidewaysScrolling(page);

  await page.reload();
  await expect(page.getByText("2 matches")).toBeVisible();

  await page.getByRole("link", { name: "Change search" }).click();
  await expect(page.getByLabel("Minimum in mm")).toHaveValue("50");
  await page.goBack();
  await expect(page.getByText("2 matches")).toBeVisible();
});

test("sort the matches, and keep the order after a reload", async ({ page }) => {
  await page.goto("/results?gender=women&lens=48-58&bridge=16-20");
  await expect(page.getByText("4 matches")).toBeVisible();
  await page.getByLabel("Sort by").selectOption({ label: "Name: A to Z" });
  await expect(page).toHaveURL("/results?gender=women&lens=48-58&bridge=16-20&sort=name");
  const headings = page.getByRole("heading", { level: 2 });
  await expect(headings).toHaveText(["Acme Middle", "Acme Narrow", "Acme Near", "Acme Wide"]);
  await page.reload();
  await expect(headings).toHaveText(["Acme Middle", "Acme Narrow", "Acme Near", "Acme Wide"]);
  await expect(page.getByLabel("Sort by")).toHaveValue("name");
});

test("search by bridge width only", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Women" }).check();
  await page.getByRole("group", { name: "Lens width" }).getByLabel("Any").check();
  await page.getByRole("group", { name: "Bridge width" }).getByLabel("Size in mm").fill("18");
  await page.getByRole("button", { name: "Find glasses" }).click();
  await expect(page).toHaveURL("/results?gender=women&bridge=18");
  await expect(page.getByText("2 matches")).toBeVisible();
  await expect(page.getByText("Women, lens any size, bridge 18 mm")).toBeVisible();
});

test("retailer links go to the product page in a new tab", async ({ page, context }) => {
  await context.route("https://opticians.asda.com/**", (route) =>
    route.fulfill({ contentType: "text/html", body: "<h1>Retailer</h1>" }),
  );
  await page.goto("/results?gender=women&lens=52&bridge=18");
  const opened = page.waitForEvent("popup");
  await page.getByRole("link", { name: /View at Asda Opticians/ }).click();
  expect((await opened).url()).toBe("https://opticians.asda.com/glasses/details/2");
});

test("no results", async ({ page }) => {
  await page.goto("/results?gender=women&lens=55&bridge=18");
  await expect(page.getByText("0 matches")).toBeVisible();
  await expect(page.getByText(/No glasses match/)).toBeVisible();
});

test("broken link leads back to the search", async ({ page }) => {
  await page.goto("/results?gender=women");
  await page.getByRole("link", { name: "Start a search" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Find glasses that fit" })).toBeVisible();
});

test("pages have no browser errors and stay out of search engines", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  for (const address of ["/", "/results?gender=men&lens=56&bridge=19"]) {
    await page.goto(address);
    await page.waitForLoadState("networkidle");
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  }
  expect(errors).toEqual([]);
});
