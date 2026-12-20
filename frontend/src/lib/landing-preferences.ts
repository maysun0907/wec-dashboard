import { LOCALE_COOKIE, type Locale } from "@/i18n/config";
import { SEASON_COOKIE, isSeasonYear } from "@/lib/public-routing";

// These non-sensitive preferences only affect "/" redirects. A Server Action
// would render the old page again right before navigating away from it.
function save(name: string, value: string | null) {
  const maxAge = value === null ? 0 : 365 * 24 * 60 * 60;
  try {
    const secure = location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${name}=${encodeURIComponent(value ?? "")}; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`;
  } catch {
    // Navigation via the explicit URL works even when cookies are disabled.
  }
}

export function rememberLocale(locale: Locale) {
  save(LOCALE_COOKIE, locale);
}

export function rememberSeason(year: number | null) {
  if (year === null || isSeasonYear(year)) save(SEASON_COOKIE, year?.toString() ?? null);
}
