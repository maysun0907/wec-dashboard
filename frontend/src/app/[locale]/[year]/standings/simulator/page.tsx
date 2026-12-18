import { ClientMessages } from "@/i18n/client-messages";
import { Suspense } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { ComparisonLoading } from "@/components/comparison-status";
import { ChampionshipSimulator } from "@/components/simulator";
import { PageHeader } from "@/components/page-header";
import { PublicLink } from "@/components/public-link";
import { localizeEvent } from "@/lib/locale-names";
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
  const events = eventsRaw.map((e) => localizeEvent(e, locale));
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
            drivers={drivers}
            teams={teams}
            driversByClass={{
              HYPERCAR: hyperDrivers,
              LMP1: [],
              LMP2: [],
              LMGT3: lmgt3Drivers,
              LMGTE_PRO: [],
              LMGTE_AM: [],
            }}
            manufacturersByClass={{ HYPERCAR: hyperManufacturers }}
            teamsByClass={{ LMGT3: lmgt3Teams }}
          />
        </Suspense>
      </ClientMessages>
    </div>
  );
}
