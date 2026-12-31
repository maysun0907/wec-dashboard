import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { expectDefaultComparison, isolateImages } from "./comparison-ready";
import { LOCALES } from "../src/i18n/config";
import { localizeEventName } from "../src/lib/locale-names";

// Run only against a locally built frontend + isolated database, never load
// test production. Entity IDs are discovered from that database's API.
const api = "http://127.0.0.1:8000/api/v1";
const routes = ["", "/races", "/standings", "/standings/simulator", "/drivers", "/drivers/compare", "/teams", "/cars", "/circuits", "/manufacturers/compare", "/genesis-wec"];

test("all page families render in both languages", async ({ page, request }) => {
  test.setTimeout(240000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(`${page.url()}: ${error.message}`));
  await isolateImages(page);
  const seasons = await (await request.get(`${api}/seasons`)).json();
  for (const locale of ["en", "ko"]) {
    for (const path of [...routes.map((r) => `/${locale}/2026${r}`), ...["live", "rules", "stats", "seasons/compare"].map((r) => `/${locale}/${r}`)]) {
      const response = await page.goto(path);
      expect(response?.status(), path).toBe(200);
      await expect(page.locator("h1").first(), path).toBeVisible();
      await expect(page.locator("body")).not.toContainText("Application error");
      await expectDefaultComparison(page, path.replace(`/${locale}`, ""), seasons);
    }
    for (const family of ["events", "drivers", "teams", "circuits", "cars"]) {
      const items = await (await request.get(`${api}/${family}?year=2026`)).json();
      const path = `/${locale}/${family === "events" ? "races" : family}/${family === "cars" ? items[0].slug : items[0].id}`;
      expect((await page.goto(path))?.status(), path).toBe(200);
      await expect(page.locator("h1").first()).toBeVisible();
      // Let lazy chart requests settle before unloading the document.
      // WebKit reports aborted navigation fetches as access-control errors.
      await page.waitForLoadState("networkidle");
    }
    const manufacturers = await (await request.get(`${api}/standings/manufacturers?year=2026&raceClass=HYPERCAR`)).json();
    expect((await page.goto(`/${locale}/manufacturers/${manufacturers[0].manufacturerId}`))?.status()).toBe(200);
    await expect(page.locator("h1")).toBeVisible();
    await page.waitForLoadState("networkidle");
  }
  expect(errors).toEqual([]);
});

test("compare removal preserves Korean and season, including empty selection", async ({ page }) => {
  await page.goto("/ko/2025/drivers/compare");
  await expect(page.getByRole("button", { name: / 제거$/ }).first()).toBeVisible();
  while (await page.getByRole("button", { name: / 제거$/ }).count()) {
    const buttons = page.getByRole("button", { name: / 제거$/ });
    const count = await buttons.count();
    await buttons.first().click();
    await expect(buttons).toHaveCount(count - 1);
    await expect(page).toHaveURL(/\/ko\/2025\/drivers\/compare\?/);
  }
  await expect(page).toHaveURL(/ids=/);
});

test("search uses the selected season and handles network errors", async ({ page }) => {
  await page.goto("/en/2025/drivers");
  const requested: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    requested.push(route.request().url());
    await route.abort();
  });
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("Search is unavailable");
  expect(requested.length).toBe(3);
  expect(requested.every((url) => new URL(url).searchParams.get("year") === "2025")).toBe(true);
});

test("homepage has no serious accessibility violations or mobile overflow", async ({ page }) => {
  await page.goto("/en/2026");
  await expect(page.locator("h1")).toBeVisible();
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(results.violations.filter((v) => ["critical", "serious"].includes(v.impact ?? ""))).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});

test("language and season switches preserve navigation without rerendering the previous page", async ({ page }) => {
  const actions: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.headers()["next-action"]) actions.push(request.url());
  });
  await page.goto("/en/2026/drivers");
  await page.getByRole("combobox", { name: "Language", exact: true }).selectOption("ko");
  await expect(page).toHaveURL(/\/ko\/2026\/drivers$/);
  await page.locator("[data-season-switcher]").click();
  await page.getByRole("option", { name: "2025", exact: true }).click();
  await expect(page).toHaveURL(/\/ko\/2025\/drivers$/);
  await expect(page.locator("[data-season-switcher]")).toContainText("2025");
  await page.locator("[data-season-switcher]").click();
  await page.getByRole("option", { name: "2026", exact: true }).click();
  await expect(page).toHaveURL(/\/ko\/2026\/drivers$/);
  await expect(page.locator("[data-season-switcher]")).toContainText("2026");
  await page.goto("/");
  await expect(page).toHaveURL(/\/ko\/2026$/);
  await page.locator("[data-season-switcher]").click();
  await page.getByRole("option").filter({ hasText: "(2026)" }).click();
  await expect.poll(async () => (await page.context().cookies()).some((c) => c.name === "wec_season")).toBe(false);
  expect(actions).toEqual([]);
});

test("switches use explicit URLs even without cookie storage", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(document, "cookie", {
      get: () => "",
      set: () => { throw new DOMException("Cookies disabled", "SecurityError"); },
    });
  });
  await page.goto("/en/2026/drivers");
  await page.locator("[data-locale-switcher]").selectOption("ja");
  await expect(page).toHaveURL(/\/ja\/2026\/drivers$/);
  await page.locator("[data-season-switcher]").click();
  await page.getByRole("option", { name: "2025", exact: true }).click();
  await expect(page).toHaveURL(/\/ja\/2025\/drivers$/);
});

test("mobile navigation opens, navigates and closes", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/en/2026");
  const trigger = page.locator("[data-mobile-menu-trigger]");
  await trigger.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await trigger.click();
  await page.getByRole("dialog").getByRole("link", { name: "Races", exact: true }).click();
  await expect(page).toHaveURL(/\/en\/2026\/races$/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("local images cache in the browser without overriding public page cache rules", async ({ request }) => {
  for (const path of ["/wec-logo.png", "/cars/ferrari-499p.webp", "/circuits/ita.svg"]) {
    const image = await request.get(path);
    expect(image.status(), path).toBe(200);
    expect(image.headers()["content-type"]).toMatch(/^image\//);
    expect(image.headers()["cache-control"]).toBe("public, max-age=86400, stale-while-revalidate=604800");
  }
  const [driver] = await (await request.get(`${api}/drivers?year=2026`)).json();
  const profile = await request.get(`/en/drivers/${driver.id}`);
  expect(profile.status()).toBe(200);
  expect(profile.headers()["cache-control"]).toContain("s-maxage=");
  expect(profile.headers()["cache-control"]).not.toContain("max-age=86400");
});

test("search returns real drivers and navigates without losing language", async ({ page }) => {
  await page.goto("/ko/2026/drivers");
  await page.locator("header button[title$='(⌘K)']").click();
  await page.getByRole("dialog").getByRole("combobox").fill("Buemi");
  const result = page.getByRole("option").filter({ hasText: "Buemi" });
  await expect(result).toHaveCount(1);
  await result.click();
  await expect(page).toHaveURL(/\/ko\/drivers\/\d+$/);
});

test("simulator scores endurance races consistently in every language", async ({ page }) => {
  await isolateImages(page);
  await page.clock.setFixedTime(new Date("2025-01-01T00:00:00Z"));
  for (const locale of LOCALES) {
    await page.goto(`/${locale}/2025/standings/simulator`);
    for (const [name, points] of [
      ["24 Hours of Le Mans", "50/36/30"],
      ["8 Hours of Bahrain", "38/27/23"],
      ["Lone Star Le Mans", "25/18/15"],
    ] as const) {
      const heading = page.getByText(localizeEventName(name, locale), { exact: true });
      const card = page.locator('[data-slot="card"]').filter({ has: heading });
      await expect(card).toContainText(points);
    }
  }
});

test("simulator prevents duplicate podium scoring and resets, or shows the completed season", async ({ page, request }) => {
  await page.goto("/en/2026/standings/simulator");
  const events = await (await request.get(`${api}/events?year=2026`)).json() as { dateEnd: string }[];
  expect(events.length).toBeGreaterThan(0);
  if (events.every(({ dateEnd }) => dateEnd < new Date().toISOString().slice(0, 10))) {
    await expect(page.getByText("Season is complete — nothing left to simulate.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Share picks" })).toBeDisabled();
    return;
  }
  const winner = page.getByRole("combobox", { name: / Winner$/ }).first();
  await winner.click();
  await page.getByRole("option").first().click();
  const second = page.getByRole("combobox", { name: / 2nd$/ }).first();
  await second.click();
  await page.getByRole("option").first().click();
  await expect(winner).toHaveText("—");
  await expect(page).toHaveURL(/[?&]p=/);
  await page.getByRole("button", { name: "Reset picks", exact: true }).click();
  await expect(page).not.toHaveURL(/[?&]p=/);
});

test("race session tabs and class filtering preserve the selected race", async ({ page, request }) => {
  const events = await (await request.get(`${api}/events?year=2026`)).json();
  const event = await (await request.get(`${api}/events/${events[0].id}`)).json();
  await page.goto(`/ko/races/${event.id}`);
  for (const session of event.sessions) {
    const tabs = page.getByRole("tablist").first().getByRole("tab");
    const index = event.sessions.findIndex((row: { id: number }) => row.id === session.id);
    await tabs.nth(index).click();
    await expect(tabs.nth(index)).toHaveAttribute("aria-selected", "true");
    await expect(page).toHaveURL(new RegExp(`/ko/races/${event.id}`));
    await page.waitForLoadState("networkidle");
  }
  const filter = page.locator("[data-race-class-filter]").first();
  if (await filter.count()) {
    await filter.getByRole("button", { name: "LMGT3", exact: true }).click();
    await expect(filter).toHaveAttribute("data-race-class-filter", "LMGT3");
    for (const row of await filter.locator('[data-race-class="HYPERCAR"]').all()) await expect(row).toBeHidden();
  }
});

test("historical pages, legacy redirects and invalid identifiers", async ({ page }) => {
  for (const year of [2012, 2018, 2023, 2025]) {
    for (const family of ["races", "drivers", "standings"]) {
      expect((await page.goto(`/en/${year}/${family}`))?.status()).toBe(200);
      if (year === 2018) {
        expect(new URL(page.url()).pathname).toBe(`/en/2019/${family}`);
        await expect(page.locator("tbody tr").first()).toBeVisible();
      }
      await expect(page.locator("h1").first()).toBeVisible();
    }
  }
  await page.goto("/ko/bop");
  await expect(page).toHaveURL(/\/ko\/rules$/);
  expect((await page.goto("/en/races/999999999"))?.status()).toBe(404);
  expect((await page.goto("/en/drivers/999999999"))?.status()).toBe(404);
  expect((await page.goto("/en/cars/does-not-exist"))?.status()).toBe(404);
});

test("primary data and tool pages have valid accessible controls", async ({ page }) => {
  for (const path of ["/en/2026/drivers", "/en/2026/standings", "/en/2026/standings/simulator", "/ko/2026/drivers/compare", "/en/rules", "/en/live"]) {
    await page.goto(path);
    const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(result.violations.filter((v) => ["critical", "serious"].includes(v.impact ?? "")), path).toEqual([]);
  }
});
