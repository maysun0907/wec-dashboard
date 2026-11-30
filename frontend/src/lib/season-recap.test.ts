import { afterEach, describe, expect, it, vi } from "vitest";
import { unstable_cache } from "next/cache";
import { getSeasonRecap, leMansRounds } from "./season-recap";
import type { Event } from "./api";
import { localizeEvent } from "./locale-names";

vi.mock("next/cache", () => ({ unstable_cache: vi.fn((fn) => fn) }));
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

function event(id: number, name: string, circuit: string): Event {
  return { id, round: id, name, format: null, dateStart: "2024-06-15", dateEnd: "2024-06-16",
    posterUrl: null, circuit: { id, name: circuit, country: "FRA", lengthKm: 0, lapRecord: null, layoutImage: null } };
}
const texas = event(1, "Lone Star Le Mans", "Circuit of the Americas");
const france = event(2, "24 Hours of Le Mans", "Circuit de la Sarthe");

describe("shared season recap", () => {
  it("selects the French race before localization; the Texas race alone never qualifies", () => {
    expect(leMansRounds([texas])).toEqual([]);
    expect(leMansRounds([texas, france])).toEqual([france]);
    const secondEdition = { ...france, id: 4, name: "Renamed race" };
    expect(leMansRounds([france, texas, secondEdition])).toEqual([france, secondEdition]);
    expect(localizeEvent(leMansRounds([texas, france])[0]!, "ko").name).toContain("르망");
  });

  it("uses a locale-independent, JSON-safe summary and excludes unfinished or cancelled results", async () => {
    const requests: string[] = [];
    const rows = [{ raceClass: "HYPERCAR", classPosition: 1, team: "A", teamId: 4, carNumber: "7",
      drivers: "Alpha", driverRefs: [{ id: 10 }], topSpeedKph: 305 },
    { raceClass: "HYPERCAR", classPosition: 0, teamId: 5, driverRefs: [{ id: 10 }, { id: 20 }] }];
    vi.stubGlobal("fetch", async (url: string) => {
      const { pathname } = new URL(url);
      requests.push(pathname);
      const id = Number(pathname.split("/").at(-1));
      const body = pathname.includes("/events/")
        ? { sessions: [{ id: id + 10, type: "RACE", resultStatus: ["live", "final", "cancelled"][id - 1] }] }
        : pathname.endsWith("/results") ? rows : [];
      return Response.json(body);
    });
    const recap = await getSeasonRecap(2024, [texas, france, { ...texas, id: 3 }], 3600);
    expect(vi.mocked(unstable_cache).mock.calls[0]?.[2]).toEqual({
      revalidate: 3600, tags: ["wec:season:2024", "wec:catalog:2024", "wec:event:1", "wec:event:2", "wec:event:3"],
    });
    expect(requests.filter((p) => p.endsWith("/results"))).toEqual(["/api/v1/sessions/12/results"]);
    expect(JSON.parse(JSON.stringify(recap))).toEqual(recap);
    expect(recap).toMatchObject({ driverCount: 2, teamCount: 2, classesPresent: ["HYPERCAR"],
      winnersByEvent: { 1: [], 2: [{ raceClass: "HYPERCAR", row: { drivers: "Alpha", team: "A", carNumber: "7" } }], 3: [] } });
    expect(recap.winnersByEvent[2]?.[0]?.row).not.toHaveProperty("topSpeedKph");
  });

  it("doesn't cache a partial season on an upstream failure or a calendar/result mismatch", async () => {
    for (const status of [503, 404]) {
      vi.stubGlobal("fetch", async () => new Response(null, { status }));
      await expect(getSeasonRecap(2024, [france], 86400)).rejects.toMatchObject({ status });
    }
  });

  it("reads each championship table once and keeps the combined GT title separate from race winners", async () => {
    const calls: URL[] = [];
    vi.stubGlobal("fetch", async (input: string) => {
      const url = new URL(input); calls.push(url);
      const path = url.pathname;
      const body = path.includes("/events/") ? { sessions: [{ id: 9, type: "RACE", resultStatus: "final" }] }
        : path.endsWith("/results") ? ["LMP1", "LMGTE_AM"].map((raceClass) => ({
          raceClass, classPosition: 1, team: "A", carNumber: "7", drivers: "X", driverRefs: [],
        }))
        : path.endsWith("/drivers") ? [{ raceClass: "LMP1", driverId: 1, position: 1 }]
        : path.endsWith("/manufacturers") ? [{ raceClass: "GTE", manufacturerId: 9, position: 1 }] : [];
      return Response.json(body);
    });
    const recap = await getSeasonRecap(2019, [france], 86400);
    expect(recap.topManufacturer).toBeNull();
    expect(recap.topDrivers).toHaveLength(1);
    expect(recap.classesPresent).toEqual(["LMP1", "LMGTE_AM"]);
    expect(recap.champions.map((c) => c.raceClass)).toEqual(["LMP1", "GTE"]);
    const tables = calls.filter((url) => /\/standings\/(drivers|teams|manufacturers)$/.test(url.pathname));
    expect(tables).toHaveLength(3);
    expect(tables.every((url) => !url.searchParams.has("raceClass") && url.searchParams.get("year") === "2019")).toBe(true);
  });
});
