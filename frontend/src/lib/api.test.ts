import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  describeRounds,
  eventStatus,
  getAllTimeStats,
  getCarModel,
  getCircuit,
  getDriver,
  getDrivers,
  getDriverStandings,
  getEvent,
  getEvents,
  getLapChart,
  getLastCompletedEvent,
  getManufacturer,
  getNextEvent,
  getPitStops,
  getRaceEventSnapshot,
  getSessionResults,
  getSessionWeather,
  getSitemapSnapshot,
  getTeam,
  getTeams,
  getUpcomingEvents,
  isApiNotFound,
  isPlausibleSessionTime,
  RACE_CLASSES,
  raceClassLabel,
  sanitizeSessionSchedule,
  type Event,
  type Session,
} from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.unstubAllEnvs();
});

describe("race class catalogue", () => {
  it("keeps LMP2 selectable between prototype and GT classes", () => {
    expect(RACE_CLASSES).toContain("HYPERCAR");
    expect(RACE_CLASSES).toContain("LMP2");
    expect(RACE_CLASSES).toContain("LMGT3");
    expect(RACE_CLASSES.indexOf("LMP2")).toBeLessThan(
      RACE_CLASSES.indexOf("LMGT3"),
    );
    expect(raceClassLabel("LMP2")).toBe("LMP2");
  });
});

const ev = (id: number, dateStart: string, dateEnd: string): Event => ({
  id,
  round: id,
  name: `Event ${id}`,
  dateStart,
  dateEnd,
  format: null,
  posterUrl: null,
  circuit: {
    id: 1,
    name: "T",
    country: "QAT",
    lengthKm: 5,
    lapRecord: null,
    layoutImage: null,
  },
});

describe("describeRounds", () => {
  it("returns null for full-season tags", () => {
    expect(describeRounds(null)).toBeNull();
    expect(describeRounds(undefined)).toBeNull();
    expect(describeRounds("")).toBeNull();
    expect(describeRounds("All")).toBeNull();
    expect(describeRounds("various")).toBeNull();
    expect(describeRounds("  ALL  ")).toBeNull();
  });

  it("trims and returns specific round labels", () => {
    expect(describeRounds("1-3")).toBe("1-3");
    expect(describeRounds(" TBC ")).toBe("TBC");
    expect(describeRounds("4")).toBe("4");
  });
});

describe("eventStatus", () => {
  const today = new Date("2026-04-30T00:00:00Z");

  it("flags past events as completed", () => {
    expect(eventStatus(ev(1, "2026-02-27", "2026-02-28"), today)).toBe(
      "completed",
    );
  });

  it("flags future events as upcoming", () => {
    expect(eventStatus(ev(2, "2026-05-09", "2026-05-09"), today)).toBe(
      "upcoming",
    );
  });

  it("flags in-flight events as live", () => {
    expect(eventStatus(ev(3, "2026-04-29", "2026-05-01"), today)).toBe("live");
    expect(eventStatus(ev(4, "2026-04-30", "2026-04-30"), today)).toBe("live");
  });
});

describe("isPlausibleSessionTime", () => {
  const event = ev(1, "2026-04-17", "2026-04-19");

  it("accepts sessions around the event weekend", () => {
    expect(
      isPlausibleSessionTime(event, {
        startTime: "2026-04-16T08:30:00Z",
      }),
    ).toBe(true);
  });

  it("rejects missing, invalid, and clearly unrelated timestamps", () => {
    expect(isPlausibleSessionTime(event, { startTime: null })).toBe(false);
    expect(isPlausibleSessionTime(event, { startTime: "invalid" })).toBe(false);
    expect(
      isPlausibleSessionTime(event, {
        startTime: "2026-07-10T08:30:00Z",
      }),
    ).toBe(false);
  });

  it("keeps valid sessions and clears only unrelated timestamps", () => {
    const sessions: Session[] = [
      { id: 1, type: "FP1", startTime: "2026-04-16T08:30:00Z" },
      { id: 2, type: "RACE", startTime: "2026-07-10T08:30:00Z" },
      { id: 3, type: "Q", startTime: null },
    ];

    expect(sanitizeSessionSchedule(event, sessions)).toEqual([
      sessions[0],
      { ...sessions[1], startTime: null },
      sessions[2],
    ]);
  });
});

describe("getNextEvent / getUpcomingEvents / getLastCompletedEvent", () => {
  const today = new Date("2026-04-30T00:00:00Z");
  const events = [
    ev(1, "2026-02-27", "2026-02-28"), // past
    ev(2, "2026-04-18", "2026-04-18"), // past
    ev(3, "2026-05-09", "2026-05-09"), // upcoming
    ev(4, "2026-06-13", "2026-06-14"), // upcoming
    ev(5, "2026-09-27", "2026-09-27"), // upcoming
  ];

  it("getNextEvent returns the first dateStart >= today", () => {
    expect(getNextEvent(events, today)?.id).toBe(3);
  });

  it("getUpcomingEvents respects count and ordering", () => {
    const out = getUpcomingEvents(events, 2, today);
    expect(out.map((e) => e.id)).toEqual([3, 4]);
  });

  it("does not close the season while its last multi-day race is still in progress", () => {
    const finale = ev(9, "2026-04-29", "2026-05-01");
    expect(getNextEvent([finale], today)).toBe(finale);
    expect(getUpcomingEvents([finale], 3, today)).toEqual([finale]);
    expect(getLastCompletedEvent([finale], today)).toBeUndefined();
  });

  it("getLastCompletedEvent picks the most recent past event", () => {
    expect(getLastCompletedEvent(events, today)?.id).toBe(2);
  });

  it("returns undefined when no qualifying event exists", () => {
    expect(getNextEvent([], today)).toBeUndefined();
    expect(getLastCompletedEvent([], today)).toBeUndefined();
    const futureOnly = events.filter((e) => e.dateEnd >= "2026-05-01");
    expect(getLastCompletedEvent(futureOnly, today)).toBeUndefined();
  });
});

describe("API cache overrides", () => {
  type NextFetchInit = RequestInit & {
    next?: { revalidate?: number };
  };

  const stubFetch = () => {
    const fetchMock = vi.fn(
      async (input: string | URL | Request, init?: NextFetchInit) => {
        void input;
        void init;
        return new Response("[]", { status: 200 });
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  };

  it("expires only careers spanning the amended year, with a safe index fallback", async () => {
    vi.stubEnv("CACHE_REVALIDATION_SECRET", "x".repeat(32));
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-07-10T12:00Z"));
    const fetchMock = vi.fn(async (input: string, init?: NextFetchInit) => {
      void init;
      const path = new URL(input).pathname;
      if (path.endsWith("/profiles")) return Response.json({ drivers: { 7: [2016, 2025] } });
      if (path.endsWith("/events")) return Response.json([ev(1, "2026-07-12", "2026-07-12")]);
      return Response.json({});
    });
    vi.stubGlobal("fetch", fetchMock);
    await getDriver(7);
    expect(fetchMock).toHaveBeenLastCalledWith(expect.stringContaining("/drivers/7?revision=career-v2"),
      expect.objectContaining({ next: { revalidate: 60,
        tags: ["wec:profile-roster", "wec:season:2016", "wec:season:2025"] } }));
    await getTeam(12);
    expect(fetchMock).toHaveBeenLastCalledWith(expect.stringContaining("/teams/12"),
      expect.objectContaining({ next: { revalidate: 60, tags: ["wec:career", "wec:season:latest"] } }));
  });

  it("preserves the existing session and standings cache defaults", async () => {
    const fetchMock = stubFetch();

    await getSessionResults(1);
    await getLapChart(1);
    await getPitStops(1);
    await getSessionWeather(1);
    await getDriverStandings("HYPERCAR", 2026);

    expect(
      fetchMock.mock.calls.map(([, init]) => init?.next?.revalidate),
    ).toEqual([60, 300, 300, 600, 300]);
  });

  it("passes explicit cache windows through both endpoint families", async () => {
    const fetchMock = stubFetch();

    await getSessionResults(1, { revalidate: 86_400 });
    await getDriverStandings("HYPERCAR", 2026, { revalidate: 3_600 });

    expect(
      fetchMock.mock.calls.map(([, init]) => init?.next?.revalidate),
    ).toEqual([86_400, 3_600]);
  });

  it("keeps catalog share cards separate from the results cache", async () => {
    const fetchMock = stubFetch();
    const card = { cardOnly: true };
    await getDriver(3, null, card);
    await getManufacturer(5, null, card);
    await getCarModel("test-car", null, card);
    await getTeam(4, null, card);
    await getCircuit(2, card);
    expect(fetchMock).toHaveBeenCalledTimes(5);
    for (const [url, opts] of fetchMock.mock.calls) {
      expect(String(url)).toContain("revision=profile-card-v1");
      expect(opts?.next).toEqual({ revalidate: 604_800, tags: ["wec:profile-cards"] });
    }
    await getDriver(3, null, { revalidate: 60 });
    expect(fetchMock).toHaveBeenLastCalledWith(expect.stringMatching(/drivers\/3$/),
      expect.objectContaining({ next: { revalidate: 60, tags: ["wec:career", "wec:season:latest"] } }));
  });

  it("passes explicit weekly cache windows to detail endpoints", async () => {
    const fetchMock = stubFetch();
    const weekly = { revalidate: 604_800 };

    await getEvent(1, weekly);
    await getCircuit(2, weekly);
    await getDriver(3, null, weekly);
    await getTeam(4, null, weekly);
    await getManufacturer(5, null, weekly);
    await getCarModel("test-car", null, weekly);
    await getSessionResults(6, weekly);

    expect(fetchMock).toHaveBeenCalledTimes(7);
    expect(
      fetchMock.mock.calls.map(([, init]) => init?.next?.revalidate),
    ).toEqual(Array(7).fill(604_800));
  });

  it("uses the requested revision in cancellable browser reads without a Next cache", async () => {
    const fetchMock = stubFetch();
    const { signal } = new AbortController();
    await getPitStops(123, { signal, revision: "update+1" });
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/sessions\/123\/pit-stops\?revision=update%2B1$/), { signal },
    );
  });

  it("does not fetch extra calendars for direct catalog reads or explicit overrides", async () => {
    const fetchMock = stubFetch();
    const { signal } = new AbortController();
    await getDrivers(2025, { signal });
    await getTeams(2025, { signal });
    await getDrivers(2026, { revalidate: 60 });
    expect(fetchMock.mock.calls.map(([url]) => new URL(String(url)).pathname))
      .toEqual(["/api/v1/drivers", "/api/v1/teams", "/api/v1/drivers"]);
  });

  it("preserves backend status codes so only real 404s become not-found", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response("busy", {
          status: 503,
          statusText: "Service Unavailable",
        }),
      ),
    );

    let error: unknown;
    try {
      await getEvents(2026);
    } catch (caught) {
      error = caught;
    }

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 503, path: "/api/v1/events?year=2026" });
    expect(isApiNotFound(error)).toBe(false);
    expect(isApiNotFound(new ApiError("/missing", 404, "Not Found"))).toBe(
      true,
    );
  });

  it("drops every result-derived detail cache to 60 seconds during race week", async () => {
    vi.useFakeTimers();
    vi.stubEnv("CACHE_REVALIDATION_SECRET", "");
    vi.setSystemTime(new Date("2026-07-10T12:00:00Z"));
    const fetchMock = vi.fn(
      async (input: string | URL | Request, _init?: NextFetchInit) => {
        void _init;
        const event = ev(1, "2026-07-12", "2026-07-12");
        const body = new URL(String(input)).pathname === "/api/v1/events"
          ? [event]
          : { ...event, sessions: [] };
        return new Response(JSON.stringify(body), { status: 200 });
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    await getDriver(7, 2026);
    await getRaceEventSnapshot(1);
    await getCircuit(9);
    await getAllTimeStats();
    await getDrivers(2026);
    await getTeams(2026);

    expect(
      fetchMock.mock.calls.map(([, init]) => init?.next?.revalidate),
    ).toEqual([
      21_600, 60,
      604_800, 60, 60,
      21_600, 60,
      21_600, 60,
      21_600, 60,
      21_600, 60,
    ]);
  });

  it("reads an old event without consulting the latest season schedule", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-07-10T12:00:00Z"));
    const fetchMock = vi.fn(
      async (input: string | URL | Request, _init?: NextFetchInit) => {
        void _init;
        const body = { ...ev(999, "2024-07-12", "2024-07-12"), sessions: [] };
        return new Response(JSON.stringify(body), { status: 200 });
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    await getRaceEventSnapshot(999);

    expect(
      fetchMock.mock.calls.map(([, init]) => init?.next?.revalidate),
    ).toEqual([604_800]);
    expect(String(fetchMock.mock.calls[0]?.[0])).toMatch(/\/events\/999$/);
  });
});

describe("sitemap API snapshot", () => {
  it("reads one dedicated inventory with a daily fallback, independent of race-week requests", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}"));
    vi.stubGlobal("fetch", fetchMock);
    await getSitemapSnapshot();
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/api\/v1\/seasons\/sitemap$/),
      expect.objectContaining({ next: { revalidate: 86400, tags: ["wec:sitemap"] } }));
  });
});
