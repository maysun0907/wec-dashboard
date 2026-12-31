import { seasonParams } from "@/lib/prerender";
import { ClientMessages } from "@/i18n/client-messages";
import { Suspense } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { ComparisonLoading } from "@/components/comparison-status";
import { ChampionshipSimulator } from "@/components/simulator";
import { PageHeader } from "@/components/page-header";
import { PublicLink } from "@/components/public-link";
import { localizeEventName } from "@/lib/locale-names";
import { isLocale } from "@/i18n/config";
import {
  getDriverStandings,
  getDrivers,
  getEvents,
  getManufacturerStandings,
  getTeamStandings,
  getTeams,
} from "@/lib/api";
import { requireSeasonYear, type SeasonPageProps } from "@/lib/season";
import { dashboardPageMetadata } from "@/lib/dashboard-metadata";
import { seasonDataRevalidateSeconds } from "@/lib/cache-policy";

export function generateStaticParams() {
  return seasonParams();
}

export const generateMetadata = async ({ params }: SeasonPageProps) =>
  dashboardPageMetadata("standingsSimulator", "/standings/simulator", requireSeasonYear((await params).year));

export default async function SimulatorPage({ params }: SeasonPageProps) {
  const year = requireSeasonYear((await params).year);
  const eventsRaw = await getEvents(year);
  const revalidate = seasonDataRevalidateSeconds(eventsRaw);
  const [
    drivers,
    teams,
    hyperDrivers,
    lmgt3Drivers,
    hyperManufacturers,
    lmgt3Teams,
  ] = await Promise.all([
    getDrivers(year, { revalidate }),
    getTeams(year, { revalidate }),
    getDriverStandings("HYPERCAR", year, { revalidate }),
    getDriverStandings("LMGT3", year, { revalidate }),
    getManufacturerStandings("HYPERCAR", year, { revalidate }),
    getTeamStandings("LMGT3", year, { revalidate }),
  ]);
  const rawLocale = await getLocale();
  const locale = isLocale(rawLocale) ? rawLocale : "en";
  const events = eventsRaw.map(({ id, round, name, dateStart, dateEnd }) => ({
    id, round, name, dateStart, dateEnd, label: localizeEventName(name, locale),
  }));
  const driverRanks = (rows: typeof hyperDrivers) =>
    rows.map(({ driverId, driverName, position, points }) => ({ driverId, driverName, position, points }));
  const t = await getTranslations("simulator");

  return (
    <div className="space-y-6">
      <PublicLink
        href="/standings"
        className="inline-flex items-center text-sm text-muted-foreground hover:text-foreground"
      >
        {t("back")}
      </PublicLink>

      <PageHeader
        eyebrow={t("eyebrow")}
        title={t("title")}
        description={t("description")}
      />

      <ClientMessages sections={["simulator"]}>
        <Suspense fallback={<ComparisonLoading />}>
          <ChampionshipSimulator
            key={year}
            events={events}
            drivers={drivers.map(({ id, name, carNumber, raceClass, rounds }) =>
              ({ id, name, carNumber, raceClass, rounds }))}
            teams={teams.map(({ id, name, carNumber, raceClass, manufacturer }) =>
              ({ id, name, carNumber, raceClass, manufacturer }))}
            driversByClass={{
              HYPERCAR: driverRanks(hyperDrivers),
              LMP1: [],
              LMP2: [],
              LMGT3: driverRanks(lmgt3Drivers),
              LMGTE_PRO: [],
              LMGTE_AM: [],
            }}
            manufacturersByClass={{
              HYPERCAR: hyperManufacturers.map(({ manufacturerName, position, points }) =>
                ({ manufacturerName, position, points })),
            }}
            teamsByClass={{
              LMGT3: lmgt3Teams.map(({ teamId, teamName, carNumber, manufacturer, position, points }) =>
                ({ teamId, teamName, carNumber, manufacturer, position, points })),
            }}
          />
        </Suspense>
      </ClientMessages>
    </div>
  );
}
