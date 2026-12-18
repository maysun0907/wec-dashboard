import type { ReactNode } from "react";
import { NextIntlClientProvider } from "next-intl";
import { getMessages } from "next-intl/server";
import type en from "../../messages/en.json";

type Catalog = typeof en;
type Section = "drivers" | "manufacturers" | "compare" | "seasons" | "standings" | "simulator" | "raceDetail";

function pick<T extends object, K extends keyof T>(source: T, keys: K[]): Partial<Pick<T, K>> {
  return Object.fromEntries(keys.map((key) => [key, source[key]])) as Partial<Pick<T, K>>;
}

// Server Components still see the entire catalog. Nested providers replace
// messages, so include common controls and chart labels in every scope.
export async function ClientMessages({ sections = [], children }: {
  sections?: Section[];
  children: ReactNode;
}) {
  const catalog = await getMessages() as Catalog;
  const messages = {
    nav: catalog.nav,
    common: catalog.common,
    home: pick(catalog.home, [
      "countdownDays", "countdownHours", "countdownMin", "countdownSec",
      "championshipProgression", "championshipProgressionSubtitle",
    ]),
    live: pick(catalog.live, ["elapsed", "remaining"]),
    raceDetail: pick(catalog.raceDetail, [
      "classPosition", "roundN", "noRoundsYet", "noRoundsForDrivers", "classView", "allClasses",
    ]),
    ...pick(catalog, sections),
  };
  return <NextIntlClientProvider messages={messages}>{children}</NextIntlClientProvider>;
}
