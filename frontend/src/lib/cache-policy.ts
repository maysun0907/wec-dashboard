/**
 * Cache windows for data that changes around a WEC event.
 *
 * The public schedule currently records the race date rather than the first
 * track session, so the active window starts six days earlier. That covers a
 * Monday-to-Sunday race week and keeps the short cache active through delayed
 * post-race ingestion.
 */
export const RACE_WEEK_REVALIDATE_SECONDS = 60;
export const OFF_WEEK_REVALIDATE_SECONDS = 60 * 60;
export const DAILY_REVALIDATE_SECONDS = 24 * 60 * 60;
export const ARCHIVE_REVALIDATE_SECONDS = 7 * DAILY_REVALIDATE_SECONDS;
export const PROFILE_REVALIDATE_SECONDS = 28 * DAILY_REVALIDATE_SECONDS;
const SOURCE_CHECK_SECONDS = 6 * OFF_WEEK_REVALIDATE_SECONDS;

// Only extend fallback windows on servers accepting collector notifications.
// Race week, missing schedules and invalid dates keep their shorter fallbacks.
export function hasCollectorNotifications(): boolean {
  return (process.env.CACHE_REVALIDATION_SECRET?.length ?? 0) >= 32;
}

export function stableReadSeconds(fallback: number): number {
  return hasCollectorNotifications() ? PROFILE_REVALIDATE_SECONDS : fallback;
}

function catalogFallback(): number {
  return hasCollectorNotifications() ? DAILY_REVALIDATE_SECONDS : SOURCE_CHECK_SECONDS;
}

/** Schedule and roster edits have their own invalidation; don't consult the
 * active calendar just to determine the cache lifetime of an old roster. */
export function catalogRevalidateSeconds(year?: number | null, now = new Date()): number {
  return year != null && year < now.getUTCFullYear()
    ? ARCHIVE_REVALIDATE_SECONDS
    : catalogFallback();
}

// Calendar pages show time-dependent race badges. Profile pages only use
// the dates to select a cache interval, not to display live session state.
export function scheduleRevalidateSeconds(year?: number | null, now = new Date()): number {
  if (year != null && year < now.getUTCFullYear()) return ARCHIVE_REVALIDATE_SECONDS;
  if (!hasCollectorNotifications()) return OFF_WEEK_REVALIDATE_SECONDS;
  // Upcoming / live / completed badges change at UTC midnight without a write.
  const midnight = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1);
  return beforeBoundary(midnight, now.getTime(), SOURCE_CHECK_SECONDS);
}

const RACE_WEEK_LEAD_DAYS = 6;
const POST_RACE_GRACE_DAYS = 2;
const CORRECTION_WINDOW_DAYS = 120;
const DAY_MS = 24 * 60 * 60 * 1000;

export type RaceWindow = {
  dateStart: string;
  dateEnd: string;
};

function eventWindow(event: RaceWindow): { start: number; end: number } | null {
  const raceStart = Date.parse(`${event.dateStart}T00:00:00.000Z`);
  const raceEnd = Date.parse(`${event.dateEnd}T23:59:59.999Z`);
  if (!Number.isFinite(raceStart) || !Number.isFinite(raceEnd) || raceEnd < raceStart) return null;

  return {
    start: raceStart - RACE_WEEK_LEAD_DAYS * DAY_MS,
    end: raceEnd + POST_RACE_GRACE_DAYS * DAY_MS,
  };
}

export function isRaceWeek(
  event: RaceWindow,
  now: Date = new Date(),
): boolean {
  const window = eventWindow(event);
  if (!window) return false;
  const timestamp = now.getTime();
  return timestamp >= window.start && timestamp <= window.end;
}

/** Select a cache duration for one race and its session data. */
export function eventDataRevalidateSeconds(
  event: RaceWindow,
  now: Date = new Date(),
): number {
  return resultWindowSeconds(event, now.getTime(),
    hasCollectorNotifications() ? SOURCE_CHECK_SECONDS : OFF_WEEK_REVALIDATE_SECONDS,
  );
}

function resultWindowSeconds(event: RaceWindow, timestamp: number, recentTtl: number): number {
  const window = eventWindow(event);
  if (!window) return OFF_WEEK_REVALIDATE_SECONDS;
  if (timestamp < window.start) {
    return beforeBoundary(window.start, timestamp, DAILY_REVALIDATE_SECONDS);
  }
  if (timestamp <= window.end) return RACE_WEEK_REVALIDATE_SECONDS;
  // Appeals can amend a finished race weeks later. Do not give a recent
  // final classification the same cache lifetime as an old archive.
  return timestamp <= window.end + CORRECTION_WINDOW_DAYS * DAY_MS
    ? recentTtl
    : ARCHIVE_REVALIDATE_SECONDS;
}

// Shorten the final off-week cache before the boundary. Allow a minute for
// background regeneration; never use zero (which opts out of ISR).
function beforeBoundary(start: number, now: number, limit: number): number {
  return Math.max(RACE_WEEK_REVALIDATE_SECONDS, Math.min(limit,
    Math.floor((start - now) / 1000) - RACE_WEEK_REVALIDATE_SECONDS,
  ));
}

/**
 * Select a cache duration for season-wide data such as standings.
 * Historical seasons can be amended, while the current season
 * drops to the race-week window whenever any round is active.
 */
export function seasonDataRevalidateSeconds(
  events: readonly RaceWindow[],
  now: Date = new Date(),
): number {
  if (!events.length) return OFF_WEEK_REVALIDATE_SECONDS;
  return Math.min(...events.map((event) => eventDataRevalidateSeconds(event, now)));
}

/** Profiles can be reused longer than official results and standings. */
export function profileRevalidateSeconds(
  events: readonly RaceWindow[], now = new Date(),
): number {
  if (!events.length) return OFF_WEEK_REVALIDATE_SECONDS;
  const timestamp = now.getTime();
  if (!hasCollectorNotifications()) {
    return Math.min(...events.map((event) =>
      resultWindowSeconds(event, timestamp, SOURCE_CHECK_SECONDS),
    ));
  }
  // A change notification expires the matching pages, including past
  // seasons. Never let the longer fallback run into a live weekend.
  // A new season is published via the seasons tag, not the wall clock.
  // A Dec 31 build must not expire the entire archive at midnight.
  let ttl = PROFILE_REVALIDATE_SECONDS;
  for (const event of events) {
    const window = eventWindow(event);
    if (!window) return OFF_WEEK_REVALIDATE_SECONDS;
    if (timestamp > window.end) continue;
    if (timestamp >= window.start) return RACE_WEEK_REVALIDATE_SECONDS;
    ttl = beforeBoundary(window.start, timestamp, ttl);
  }
  return ttl;
}
