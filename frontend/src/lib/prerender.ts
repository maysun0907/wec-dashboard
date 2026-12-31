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

export async function profileCardParams(kind: keyof typeof profileLimits) {
  if (!(await shouldWarm())) return [];
  const index = await profileYears().catch(() => null);
  if (!index?.[kind]) return [];
  const ids = Object.keys(index[kind]).filter((id) => parsePublicId(id) !== null);
  return ids.slice(0, profileLimits[kind]).map((id) => ({ id }));
}

export async function profileParams(kind: keyof typeof profileLimits) {
  return localized(await profileCardParams(kind));
}

async function archiveSeasons() {
  if (!(await shouldWarm())) return [];
  const snapshot = await getSitemapSnapshot().catch(() => null);
  return (snapshot?.seasons ?? []).filter((s) => isSeasonYear(s.year)).slice(0, 16);
}

export async function raceCardParams() {
  const ids = (await archiveSeasons()).flatMap((s) => s.events);
  return ids.map(String).filter((id) => parsePublicId(id) !== null)
    .slice(0, 120).map((id) => ({ id }));
}

export async function raceParams() {
  return localized(await raceCardParams());
}

export async function seasonParams() {
  return localized((await archiveSeasons()).map((s) => ({ year: String(s.year) })));
}

export async function localeParams() {
  return (await shouldWarm()) ? localized([{}]) : [];
}

export async function carParams() {
  return localized((await archiveSeasons())
    .flatMap((s) => s.cars.filter(isCarSlug).slice(0, 25)
      .map((slug) => ({ year: String(s.year), slug }))));
}

// Cars can run for several years. A single share image serves every
// appearance of a model, regardless of season or language.
export async function carCardParams() {
  const slugs = (await archiveSeasons()).flatMap((s) => s.cars.filter(isCarSlug));
  return [...new Set(slugs)].slice(0, 140).map((slug) => ({ slug }));
}
