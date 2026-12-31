import { expect, test, type Page } from "@playwright/test";

function observeToolRequests(page: Page) {
  const renders: string[] = [];
  const api: URL[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.port === "8000" && url.pathname.startsWith("/api/v1/")) api.push(url);
    if (url.port === "3000" && (request.isNavigationRequest() ||
      request.headers().rsc === "1" || url.searchParams.has("_rsc"))) renders.push(url.pathname);
  });
  return { renders, api };
}

test("driver picks retry Railway, reuse loaded rows and keep history without page renders", async ({ page }) => {
  await page.goto("/en/2025/drivers/compare?ids=#form");
  await expect(page.getByText("Pick at least one driver to start comparing.")).toBeVisible();
  const { renders, api } = observeToolRequests(page);

  await page.route("**/api/v1/drivers/*/comparison?*", (route) => route.fulfill({
    status: 503, headers: { "access-control-allow-origin": "http://localhost:3000" }, body: "{}",
  }), { times: 1 });
  await page.getByRole("button", { name: "Add driver" }).click();
  await page.getByRole("option").first().click();
  await expect(page.getByRole("alert").filter({ hasText: "temporarily down" })).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("table").first()).toBeVisible();
  const link = page.url();
  const requests = api.length;
  expect(requests).toBe(2);
  expect(api.every((url) => url.searchParams.get("year") === "2025" && url.pathname.endsWith("/comparison"))).toBe(true);

  await page.getByRole("button", { name: /^Remove / }).click();
  await expect(page.getByText("Pick at least one driver to start comparing.")).toBeVisible();
  await expect(page).toHaveURL(/ids=&class=HYPERCAR#form$/);
  await page.goBack();
  await expect(page).toHaveURL(link);
  await expect(page.getByRole("table").first()).toBeVisible();
  expect(api).toHaveLength(requests);
  expect(renders).toEqual([]);

  await page.reload();
  await expect(page.getByRole("table").first()).toBeVisible();
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
    "href", "https://www.wecdash.com/en/2025/drivers/compare",
  );
});

test("changing comparison class uses the selected class without Vercel navigation", async ({ page }) => {
  await page.goto("/en/2025/drivers/compare");
  await expect(page.getByRole("table").first()).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "Loading" })).toHaveCount(0);
  const { renders, api } = observeToolRequests(page);
  await page.getByRole("button", { name: "LMGT3", exact: true }).click();
  await expect(page).toHaveURL(/\?class=LMGT3$/);
  await expect(page.getByRole("button", { name: "LMGT3", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Class results across LMGT3 rounds completed so far.")).toBeVisible();
  expect(api.length).toBeGreaterThan(0);
  expect(api.every((url) => url.searchParams.get("raceClass") === "LMGT3")).toBe(true);
  expect(renders).toEqual([]);
});

test("manufacturer comparisons reuse the shell data and honor empty and shared links", async ({ page }) => {
  await page.goto("/en/2025/manufacturers/compare");
  const remove = page.getByRole("button", { name: /^Remove / });
  await expect(remove).toHaveCount(3);
  const { renders, api } = observeToolRequests(page);
  for (let count = 2; count >= 0; count--) {
    await remove.first().click();
    await expect(remove).toHaveCount(count);
  }
  await expect(page).toHaveURL(/\?ids=$/);
  await page.goBack();
  await expect(remove).toHaveCount(1);
  expect(api).toEqual([]);
  expect(renders).toEqual([]);
  await page.reload();
  await expect(remove).toHaveCount(1);
});

test("season selection fetches only the added season and reuses it on back/forward", async ({ page }) => {
  await page.goto("/en/seasons/compare?years=2025#results");
  const card = (year: number) => page.locator('[data-slot="card-title"]').filter({ hasText: new RegExp(`^${year}$`) });
  await expect(card(2025)).toBeVisible();
  const { renders, api } = observeToolRequests(page);
  await page.getByText("Add season", { exact: true }).click();
  await page.getByRole("button", { name: "2024", exact: true }).click();
  await expect(card(2024)).toBeVisible();
  await expect(page).toHaveURL(/years=2025%2C2024#results$/);
  const count = api.length;
  expect(count).toBeGreaterThan(0);
  expect(api.every((url) => url.searchParams.get("year") === "2024")).toBe(true);
  await page.goBack();
  await expect(card(2024)).toHaveCount(0);
  await page.goForward();
  await expect(card(2024)).toBeVisible();
  expect(api).toHaveLength(count);
  expect(renders).toEqual([]);
});

test("completed-season simulator and tool queries share a public ISR shell", async ({ request }) => {
  for (const [path, query] of [
    ["/en/2024/drivers/compare", "ids=&class=LMGT3"],
    ["/en/2024/manufacturers/compare", "ids="],
    ["/en/2024/standings/simulator", "p=ignored-on-server"],
    ["/en/seasons/compare", "years=2024"],
  ]) {
    const base = await request.get(path);
    const shared = await request.get(`${path}?${query}`);
    expect(base.ok(), path).toBe(true);
    expect(shared.headers()["x-nextjs-cache"], path).toBe("HIT");
    // Only the season picker reads just the season inventory. With collector
    // notifications enabled its fallback extends from one week to four.
    const ttl = path === "/en/seasons/compare" ? /s-maxage=(604800|2419200),/ : /s-maxage=604800,/;
    expect(shared.headers()["cache-control"], path).toMatch(ttl);
    expect(shared.headers()["cache-control"]).toBe(base.headers()["cache-control"]);
    expect(await base.text()).toBe(await shared.text());
  }
});
