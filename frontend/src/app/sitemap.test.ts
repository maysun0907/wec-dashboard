import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getSitemapSnapshot, type SitemapSnapshot } from "@/lib/api";
import sitemap from "./sitemap";
import { LOCALES } from "@/i18n/config";

vi.mock("@/lib/api", () => ({
  getSitemapSnapshot: vi.fn(),
}));

function sitemapSnapshot(): SitemapSnapshot {
  return {
    seasons: [{ year: 2025, events: [101], cars: ["test-car"] },
      { year: 2026, events: [101], cars: ["test-car"] }],
    drivers: [201], teams: [301], circuits: [1], manufacturers: [601],
  };
}

describe("sitemap", () => {
  beforeEach(() => {
    process.env.NEXT_PUBLIC_SITE_URL = "https://www.wecdash.com";
    vi.mocked(getSitemapSnapshot).mockResolvedValue(sitemapSnapshot());
  });

  afterEach(() => {
    delete process.env.NEXT_PUBLIC_SITE_URL;
    vi.clearAllMocks();
  });

  it("lists canonical locale and season URLs without legacy pages", async () => {
    const urls = (await sitemap()).map((entry) => entry.url);

    expect(urls).toContain("https://www.wecdash.com/en/2026/standings");
    expect(urls).toContain("https://www.wecdash.com/ko/2025/races");
    expect(urls).toContain("https://www.wecdash.com/en/rules");
    expect(urls).toContain("https://www.wecdash.com/ko/2026/genesis-wec");
    expect(urls).not.toContain("https://www.wecdash.com/ko/genesis-wec");
    expect(urls).not.toContain("https://www.wecdash.com/ko/2025/genesis-wec");
    expect(urls).not.toContain("https://www.wecdash.com/standings");
    expect(urls).not.toContain("https://www.wecdash.com/bop");
  });

  it("publishes reciprocal language alternates with English x-default", async () => {
    const entries = await sitemap();
    const en = entries.find(
      (entry) => entry.url === "https://www.wecdash.com/en/2026/standings",
    );
    const ko = entries.find(
      (entry) => entry.url === "https://www.wecdash.com/ko/2026/standings",
    );

    const expected = {
      ...Object.fromEntries(LOCALES.map((locale) => [locale, `https://www.wecdash.com/${locale}/2026/standings`])),
      "x-default": "https://www.wecdash.com/en/2026/standings",
    };
    expect(en?.alternates?.languages).toEqual(expected);
    expect(ko?.alternates?.languages).toEqual(expected);
  });

  it("deduplicates repeated event and entity URLs", async () => {
    const snapshot = sitemapSnapshot();
    snapshot.seasons[0]!.events = [101, 101];
    snapshot.drivers.push(snapshot.drivers[0]!);
    vi.mocked(getSitemapSnapshot).mockResolvedValue(snapshot);
    const entries = await sitemap();
    const urls = entries.map((entry) => entry.url);

    expect(new Set(urls).size).toBe(urls.length);
    expect(urls.filter((url) => url.endsWith("/en/races/101"))).toHaveLength(1);
    expect(urls.filter((url) => url.endsWith("/ko/races/101"))).toHaveLength(1);
    expect(urls).toContain("https://www.wecdash.com/en/drivers/201");
    expect(urls).toContain("https://www.wecdash.com/ko/manufacturers/601");
    expect(urls).toContain("https://www.wecdash.com/en/2025/cars/test-car");
    expect(urls).toContain("https://www.wecdash.com/ko/2026/cars/test-car");
  });

  it("does not invent modification dates from race dates or season years", async () => {
    const entries = await sitemap();
    const byUrl = new Map(entries.map((entry) => [entry.url, entry]));

    expect(
      byUrl.get("https://www.wecdash.com/en/2025/standings")?.lastModified,
    ).toBeUndefined();
    expect(
      byUrl.get("https://www.wecdash.com/en/races/101")?.lastModified,
    ).toBeUndefined();
    expect(
      byUrl.get("https://www.wecdash.com/en/2026/standings")?.lastModified,
    ).toBeUndefined();
    expect(
      byUrl.get("https://www.wecdash.com/en/drivers/201")?.lastModified,
    ).toBeUndefined();
    expect(
      byUrl.get("https://www.wecdash.com/en/rules")?.lastModified,
    ).toBeUndefined();
    expect(
      byUrl.get("https://www.wecdash.com/en/2026/cars/test-car")
        ?.lastModified,
    ).toBeUndefined();
  });

  it("never turns an inventory failure into a truncated sitemap", async () => {
    vi.mocked(getSitemapSnapshot).mockRejectedValueOnce(new Error("unavailable"));
    await expect(sitemap()).rejects.toThrow("unavailable");
  });

  it("refuses to publish a partial sitemap when season data is empty", async () => {
    const snapshot = sitemapSnapshot();
    snapshot.seasons = [];
    vi.mocked(getSitemapSnapshot).mockResolvedValue(snapshot);

    await expect(sitemap()).rejects.toThrow(
      "Cannot generate a complete sitemap without season data",
    );
  });
});
