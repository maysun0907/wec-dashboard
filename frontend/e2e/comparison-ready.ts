import { expect, type Page } from "@playwright/test";

// An external portrait or logo can't determine whether our local page works.
export async function isolateImages(page: Page) {
  await page.route(/^https?:\/\//, (route) => {
    const req = route.request();
    if (req.resourceType() === "image" && !["localhost", "127.0.0.1"].includes(new URL(req.url()).hostname)) {
      return route.abort();
    }
    return route.fallback();
  });
}

/** Don't unload comparison pages while their default selections are still fetching. */
export async function expectDefaultComparison(page: Page, path: string, seasons: readonly { year: number }[]) {
  if (path === "/seasons/compare") {
    for (const { year } of seasons.slice(0, 2)) {
      await expect(page.locator('[data-slot="card-title"]').filter({ hasText: new RegExp(`^${year}$`) })).toBeVisible();
    }
  } else if (path.endsWith("/drivers/compare")) {
    // The 2026 fixture has three distinct championship leaders selected by default.
    await expect(page.getByRole("table").first().locator("tbody tr")).toHaveCount(3);
  }
}
