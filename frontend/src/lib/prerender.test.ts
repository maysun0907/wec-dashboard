import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LOCALES } from "@/i18n/config";
import {
  carCardParams, carParams, localeParams, profileCardParams,
  profileParams, raceCardParams, raceParams, seasonParams,
} from "./prerender";
import { getEvents, getSitemapSnapshot, profileYears } from "./api";

vi.mock("./api", () => ({ getEvents: vi.fn(), getSitemapSnapshot: vi.fn(), profileYears: vi.fn() }));

beforeEach(() => {
  vi.stubEnv("VERCEL_ENV", "production");
  vi.stubEnv("CACHE_REVALIDATION_SECRET", "x".repeat(32));
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-05-01T00:00Z"));
  vi.mocked(getEvents).mockResolvedValue([
    { dateStart: "2026-06-13", dateEnd: "2026-06-14" },
  ] as Awaited<ReturnType<typeof getEvents>>);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.useRealTimers();
  vi.resetAllMocks();
});

describe("production page warmup", () => {
  it("skips previews, missing notifications, live windows and absent schedules", async () => {
    vi.stubEnv("VERCEL_ENV", "preview");
    expect(await profileParams("teams")).toEqual([]);
    vi.stubEnv("VERCEL_ENV", "production");
    vi.stubEnv("CACHE_REVALIDATION_SECRET", "");
    expect(await carParams()).toEqual([]);
    expect(getEvents).not.toHaveBeenCalled();
    vi.stubEnv("CACHE_REVALIDATION_SECRET", "x".repeat(32));
    vi.setSystemTime(new Date("2026-06-12T00:00Z"));
    expect(await profileParams("drivers")).toEqual([]);
    expect(await profileCardParams("teams")).toEqual([]);
    expect(await carCardParams()).toEqual([]);
    expect(await raceCardParams()).toEqual([]);
    expect(await seasonParams()).toEqual([]);
    expect(await localeParams()).toEqual([]);
    vi.mocked(getEvents).mockRejectedValue(new Error("offline"));
    expect(await raceParams()).toEqual([]);
    expect(profileYears).not.toHaveBeenCalled();
    expect(getSitemapSnapshot).not.toHaveBeenCalled();
  });

  it("keeps build size bounded and covers every locale with valid public params", async () => {
    vi.mocked(profileYears).mockResolvedValue({
      circuits: {}, manufacturers: {},
      drivers: { "0": [2017], "32": [2015], "9000000000": [2025] },
      teams: Object.fromEntries(Array.from({ length: 170 }, (_, i) => [i + 1, [2017]])),
    });
    vi.mocked(getSitemapSnapshot).mockResolvedValue({
      drivers: [], teams: [], manufacturers: [], circuits: [],
      seasons: [{ year: 2026, events: [123], cars: ["a-car", "../bad"] }],
    });
    expect(await profileParams("drivers")).toEqual(LOCALES.map((locale) => ({ id: "32", locale })));
    expect(await profileParams("teams")).toHaveLength(160 * LOCALES.length);
    expect(await profileCardParams("teams")).toHaveLength(160);
    expect(await profileCardParams("drivers")).toEqual([{ id: "32" }]);
    expect(await raceParams()).toContainEqual({ id: "123", locale: "ko" });
    expect(await carParams()).toEqual(LOCALES.map((locale) => ({ year: "2026", slug: "a-car", locale })));
    expect(await seasonParams()).toContainEqual({ year: "2026", locale: "ja" });
    expect(await localeParams()).toHaveLength(LOCALES.length);
    vi.mocked(profileYears).mockRejectedValue(new Error("offline"));
    expect(await profileParams("drivers")).toEqual([]);
  });

  it("warms historical cars in every language but renders one card per model or event", async () => {
    vi.mocked(getSitemapSnapshot).mockResolvedValue({
      drivers: [], teams: [], manufacturers: [], circuits: [],
      seasons: [2026, 2024, 2022, 2012, 2011].map((year) => ({
        year, events: [year, 0], cars: ["a-car", "bad/slug", "car-" + year],
      })),
    });
    expect(await seasonParams()).toHaveLength(4 * LOCALES.length);
    expect(await carParams()).toHaveLength(8 * LOCALES.length);
    expect(await carParams()).toContainEqual({ year: "2012", locale: "ja", slug: "a-car" });
    expect(await carCardParams()).toEqual(["a-car", "car-2026", "car-2024", "car-2022", "car-2012"].map((slug) => ({ slug })));
    expect(await raceCardParams()).toEqual(["2026", "2024", "2022", "2012"].map((id) => ({ id })));
  });
});
