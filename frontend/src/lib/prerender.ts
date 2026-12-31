import { LOCALES } from "@/i18n/config";
import { getEvents, getSitemapSnapshot, profileYears } from "./api";
import { hasCollectorNotifications, profileRevalidateSeconds } from "./cache-policy";
import { isCarSlug, isSeasonYear, parsePublicId } from "./public-routing";

// Only the public deployment should warm the long tail. A live weekend,
// missing schedule, or older API keeps on-demand ISR. Hard caps bound both
// origin work and the output of future builds as the archive grows.
async function shouldWarm() {
  if (process.env.VERCEL_ENV !== "production" || !hasCollectorNotifications()) return false;
  const calendar = await getEvents().catch(() => []);
  return profileRevalidateSeconds(calendar) > 3600;
}

function localized<T extends object>(rows: T[]) {
  return rows.flatMap((row) => LOCALES.map((locale) => ({ ...row, locale })));
}

const profileLimits = { drivers: 720, teams: 160, circuits: 24, manufacturers: 40 };

export async function profileParams(kind: keyof typeof profileLimits) {
  if (!(await shouldWarm())) return [];
  const index = await profileYears().catch(() => null);
  if (!index?.[kind]) return [];
  const ids = Object.keys(index[kind]).filter((id) => parsePublicId(id) !== null);
  return localized(ids.slice(0, profileLimits[kind]).map((id) => ({ id })));
}

export async function raceParams() {
  if (!(await shouldWarm())) return [];
  const snapshot = await getSitemapSnapshot().catch(() => null);
  if (!snapshot) return [];
  const ids = snapshot.seasons.flatMap((s) => s.events);
  return localized(ids.map(String).filter((id) => parsePublicId(id) !== null)
    .slice(0, 120).map((id) => ({ id })));
}

export async function standingsParams() {
  if (!(await shouldWarm())) return [];
  const snapshot = await getSitemapSnapshot().catch(() => null);
  return localized((snapshot?.seasons ?? []).filter((s) => isSeasonYear(s.year)).slice(0, 16)
    .map((s) => ({ year: String(s.year) })));
}

export async function liveParams() {
  return (await shouldWarm()) ? localized([{}]) : [];
}

export async function carParams() {
  if (!(await shouldWarm())) return [];
  const snapshot = await getSitemapSnapshot().catch(() => null);
  if (!snapshot) return [];
  return localized(snapshot.seasons.filter((s) => isSeasonYear(s.year)).slice(0, 3)
    .flatMap((s) => s.cars.filter(isCarSlug).slice(0, 25)
      .map((slug) => ({ year: String(s.year), slug }))));
}
