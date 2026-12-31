import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ARCHIVE_REVALIDATE_SECONDS,
  PROFILE_REVALIDATE_SECONDS,
  DAILY_REVALIDATE_SECONDS,
  catalogRevalidateSeconds,
  profileRevalidateSeconds,
  scheduleRevalidateSeconds,
  eventDataRevalidateSeconds,
  isRaceWeek,
  OFF_WEEK_REVALIDATE_SECONDS,
  RACE_WEEK_REVALIDATE_SECONDS,
  seasonDataRevalidateSeconds,
} from "./cache-policy";

const saoPaulo = {
  dateStart: "2026-07-12",
  dateEnd: "2026-07-12",
};

describe("race-aware cache policy", () => {
  beforeEach(() => { vi.stubEnv("CACHE_REVALIDATION_SECRET", ""); });
  afterEach(() => { vi.unstubAllEnvs(); });

  it("extends off-week fallbacks only when notification authentication is configured", () => {
    const now = new Date("2026-08-20T00:00:00Z");
    vi.stubEnv("CACHE_REVALIDATION_SECRET", "x".repeat(31));
    expect(eventDataRevalidateSeconds(saoPaulo, now)).toBe(3600);
    expect(profileRevalidateSeconds([saoPaulo], now)).toBe(21_600);
    vi.stubEnv("CACHE_REVALIDATION_SECRET", "x".repeat(32));
    expect(eventDataRevalidateSeconds(saoPaulo, now)).toBe(21_600);
    expect(seasonDataRevalidateSeconds([saoPaulo], now)).toBe(21_600);
    expect(profileRevalidateSeconds([saoPaulo], now)).toBe(PROFILE_REVALIDATE_SECONDS);
    expect(catalogRevalidateSeconds(null, now)).toBe(86_400);
    expect(profileRevalidateSeconds([], now)).toBe(3600);
    expect(scheduleRevalidateSeconds(2026, now)).toBe(21_600);
    expect(scheduleRevalidateSeconds(2026, new Date("2026-07-11T23:50Z"))).toBe(540);
    expect(scheduleRevalidateSeconds(2026, new Date("2026-07-11T23:59:59Z"))).toBe(60);
    expect(scheduleRevalidateSeconds(2025, now)).toBe(604_800);
    for (const choose of [seasonDataRevalidateSeconds, profileRevalidateSeconds]) {
      expect(choose([saoPaulo], new Date("2026-07-05T22:00Z"))).toBe(7140);
      expect(choose([saoPaulo], new Date("2026-07-12T13:00Z"))).toBe(60);
      expect(choose([saoPaulo], new Date("2026-07-14T23:59Z"))).toBe(60);
      expect(choose([saoPaulo], new Date("2027-07-12T13:00Z"))).toBe(
        choose === profileRevalidateSeconds ? PROFILE_REVALIDATE_SECONDS : ARCHIVE_REVALIDATE_SECONDS,
      );
    }
  });

  it("does not freeze results or standings during the post-race appeal window", () => {
    const now = new Date("2026-08-20T00:00:00Z");
    expect(eventDataRevalidateSeconds(saoPaulo, now)).toBe(OFF_WEEK_REVALIDATE_SECONDS);
    expect(seasonDataRevalidateSeconds([saoPaulo], now)).toBe(OFF_WEEK_REVALIDATE_SECONDS);
  });
  it("uses the fast cache from Monday of race week through post-race ingest", () => {
    expect(isRaceWeek(saoPaulo, new Date("2026-07-06T00:00:00Z"))).toBe(true);
    expect(isRaceWeek(saoPaulo, new Date("2026-07-14T23:59:59Z"))).toBe(true);
    expect(
      eventDataRevalidateSeconds(
        saoPaulo,
        new Date("2026-07-12T12:00:00Z"),
      ),
    ).toBe(RACE_WEEK_REVALIDATE_SECONDS);
  });

  it("uses daily caches for distant races and weekly caches for archives", () => {
    expect(
      eventDataRevalidateSeconds(
        saoPaulo,
        new Date("2026-06-20T00:00:00Z"),
      ),
    ).toBe(DAILY_REVALIDATE_SECONDS);
    expect(
      eventDataRevalidateSeconds(
        saoPaulo,
        new Date("2027-07-15T00:00:00Z"),
      ),
    ).toBe(ARCHIVE_REVALIDATE_SECONDS);
  });

  it("keeps season-wide data fast if any event is in race week", () => {
    const future = { dateStart: "2026-09-06", dateEnd: "2026-09-06" };
    expect(
      seasonDataRevalidateSeconds(
        [saoPaulo, future],
        new Date("2026-07-10T00:00:00Z"),
      ),
    ).toBe(RACE_WEEK_REVALIDATE_SECONDS);
  });

  it("keeps standings hourly during appeals and archives weekly", () => {
    const future = { dateStart: "2026-09-06", dateEnd: "2026-09-06" };
    expect(
      seasonDataRevalidateSeconds(
        [saoPaulo, future],
        new Date("2026-07-21T00:00:00Z"),
      ),
    ).toBe(OFF_WEEK_REVALIDATE_SECONDS);
    expect(
      seasonDataRevalidateSeconds(
        [saoPaulo],
        new Date("2027-07-21T00:00:00Z"),
      ),
    ).toBe(ARCHIVE_REVALIDATE_SECONDS);
  });

  it("does not give profile pages the hourly calendar or the weekly archive TTL", () => {
    const now = new Date("2026-08-20T00:00:00Z");
    expect(profileRevalidateSeconds([saoPaulo], now)).toBe(21_600);
    expect(catalogRevalidateSeconds(null, now)).toBe(21_600);
    expect(scheduleRevalidateSeconds(2026, now)).toBe(3600);
    expect(catalogRevalidateSeconds(2024, now)).toBe(604_800);
    expect(scheduleRevalidateSeconds(2024, now)).toBe(604_800);
    expect(profileRevalidateSeconds([], now)).toBe(3600);
    expect(profileRevalidateSeconds([saoPaulo], new Date("2027-03-01"))).toBe(604_800);
  });

  it("shortens off-week pages before the next active window, including cross-year seasons", () => {
    const previous = { dateStart: "2025-12-20", dateEnd: "2025-12-20" };
    const now = new Date("2026-07-05T22:00:00Z");
    for (const choose of [profileRevalidateSeconds, seasonDataRevalidateSeconds]) {
      expect(choose([previous, saoPaulo], now)).toBe(7140);
      expect(choose([saoPaulo], new Date("2026-07-05T23:59:59Z"))).toBe(60);
      expect(choose([saoPaulo], new Date("2026-07-06T00:00:00Z"))).toBe(60);
      expect(choose([saoPaulo], new Date("2026-07-14T23:59:59Z"))).toBe(60);
    }
  });

  it("falls back safely when schedule dates are invalid or absent", () => {
    expect(
      eventDataRevalidateSeconds(
        { dateStart: "invalid", dateEnd: "invalid" },
        new Date("2026-07-21T00:00:00Z"),
      ),
    ).toBe(OFF_WEEK_REVALIDATE_SECONDS);
    expect(
      seasonDataRevalidateSeconds([], new Date("2026-07-21T00:00:00Z")),
    ).toBe(OFF_WEEK_REVALIDATE_SECONDS);
  });
});
