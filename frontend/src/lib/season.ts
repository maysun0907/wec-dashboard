import { notFound } from "next/navigation";
import { isSeasonYear } from "@/lib/public-routing";

export type SeasonPageProps<T = object> = {
  params: Promise<T & { year: string }>;
};

export function requireSeasonYear(year: string): number {
  if (!isSeasonYear(year)) notFound();
  return Number(year);
}

/** A new calendar year can precede publication of its first WEC schedule.
 * Only the current, empty home should fall back; never remap an archive. */
export function previousPublishedSeason(
  requested: number,
  seasons: readonly { year: number; events: readonly number[] }[],
  current = new Date().getUTCFullYear(),
): number | null {
  if (requested !== current) return null;
  const candidates = seasons
    .filter((s) => isSeasonYear(s.year) && s.year < requested && s.events.length > 0)
    .map((s) => s.year);
  return candidates.length ? Math.max(...candidates) : null;
}
