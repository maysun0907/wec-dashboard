import { unstable_cache } from "next/cache";
import {
  CHAMPIONSHIP_CLASSES, RACE_CLASSES, getDriverProgression, getDriverStandings, getEvent, getManufacturerStandings,
  getSessionResults, getTeamStandings, type Event, type RaceClass, type SessionResult,
} from "./api";
import { mapWithConcurrency } from "./concurrency";
import { catalogCacheTag, eventCacheTag, seasonCacheTag } from "./public-cache";

export type RoundWinner = {
  raceClass: RaceClass;
  row: Pick<SessionResult, "team" | "carNumber" | "drivers">;
};

/** Called only for ended seasons. Keep translated labels and the wall clock
 * outside this cache. A final classification amended months later is a miss
 * for all languages on exactly the same event/season tags as its source. */
async function buildSeasonRecap(year: number, eventIds: number[], revalidate: number) {
  const opts = { revalidate };
  const drivers = new Set<number>();
  const teams = new Set<number>();
  const classes = new Set<RaceClass>();
  const rounds = await mapWithConcurrency(eventIds, 4, async (id) => {
    const { sessions } = await getEvent(id, opts);
    const race = sessions.find((s) => s.type === "RACE");
    const winners: RoundWinner[] = [];
    if (race && race.resultStatus !== "live" && race.resultStatus !== "cancelled") {
      const results = await getSessionResults(race.id, { ...opts, eventYear: year, eventId: id });
      for (const row of results) {
        if (row.teamId != null) teams.add(row.teamId);
        for (const driver of row.driverRefs) drivers.add(driver.id);
        if (row.classPosition === 1) {
          classes.add(row.raceClass);
          winners.push({ raceClass: row.raceClass, row: {
            team: row.team, carNumber: row.carNumber, drivers: row.drivers,
          } });
        }
      }
      winners.sort((a, b) => RACE_CLASSES.indexOf(a.raceClass) - RACE_CLASSES.indexOf(b.raceClass));
    }
    return [id, winners] as const;
  });
  const classesPresent = RACE_CLASSES.filter((c) => classes.has(c));
  const [drv, team, mfr] = await Promise.all([
    getDriverStandings(undefined, year, opts), getTeamStandings(undefined, year, opts),
    getManufacturerStandings(undefined, year, opts),
  ]);
  const champions = CHAMPIONSHIP_CLASSES.map((raceClass) => ({
    raceClass, driver: drv.find((d) => d.raceClass === raceClass && d.position === 1) ?? null,
    team: team.find((t) => t.raceClass === raceClass && t.position === 1) ?? null,
    manufacturer: mfr.find((m) => m.raceClass === raceClass && m.position === 1) ?? null,
  })).filter((row) => row.driver || row.team || row.manufacturer);
  const progressions = await mapWithConcurrency(classesPresent, 2, async (raceClass) => ({
    raceClass, rows: await getDriverProgression(raceClass, 5, year, opts),
  }));
  const top = year < 2021 ? "LMP1" : "HYPERCAR";
  return {
    // The persistent cache round-trips JSON; a Map would come back as {}.
    winnersByEvent: Object.fromEntries(rounds) as Record<number, RoundWinner[]>,
    classesPresent, driverCount: drivers.size, teamCount: teams.size,
    manufacturerCount: new Set(mfr.map((m) => m.manufacturerId)).size, champions,
    topDrivers: drv.filter((d) => d.raceClass === top && d.position === 1),
    topManufacturer: champions.find((c) => c.raceClass === top)?.manufacturer ?? null,
    progressions: progressions.filter((p) => p.rows.length > 0),
  };
}

export function getSeasonRecap(year: number, events: Event[], revalidate: number) {
  const ids = events.map((e) => e.id);
  return unstable_cache(buildSeasonRecap, ["season-recap-v2", process.env.NEXT_PUBLIC_API_URL ?? "local"], {
    revalidate, tags: [seasonCacheTag(year), catalogCacheTag(year), ...ids.map(eventCacheTag)],
  })(year, ids, revalidate);
}

/** An American Lone Star Le Mans is not the French 24-hour race. Match
 * source names before translation, including legacy circuit-only names. */
export function leMansRounds(events: Event[]) {
  return events.filter((e) => /\b24\s*(?:hours? of le mans|heures du mans)\b/i.test(e.name)
    || /\bsarthe\b/i.test(e.circuit.name) || /^le mans$/i.test(e.circuit.name));
}
