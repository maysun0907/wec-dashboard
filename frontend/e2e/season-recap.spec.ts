import { expect, test } from "@playwright/test";
import { LOCALES } from "../src/i18n/config";

test("season homes keep both French editions in the cross-year championship, across locales", async ({ request }) => {
  const response = await request.get("http://127.0.0.1:8000/api/v1/events?year=2019");
  const events = await response.json() as { id: number; name: string }[];
  const editions = events.filter((e) => /24 hours of le mans/i.test(e.name));
  expect(editions).toHaveLength(2);
  for (const locale of LOCALES) {
    const home = await request.get(`/${locale}/2019`);
    expect(home.status()).toBe(200);
    const html = await home.text();
    expect(html.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/)?.[1]).toContain("2019");
    expect(html).toContain("Fernando Alonso");
    expect(html).toContain("Kazuki Nakajima");
    for (const { id } of editions) {
      // A round-grid link plus at least one winning class in its spotlight.
      expect(html.split(`href="/${locale}/races/${id}"`).length - 1).toBeGreaterThan(1);
    }
    expect(home.headers()["cache-control"]).toContain("s-maxage=604800,");
  }
});
