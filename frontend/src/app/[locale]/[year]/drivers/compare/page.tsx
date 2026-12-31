import { seasonParams } from "@/lib/prerender";
import { ClientMessages } from "@/i18n/client-messages";
import { Suspense } from "react";
import { getTranslations } from "next-intl/server";
import { ComparisonLoading } from "@/components/comparison-status";
import { DriverComparison } from "@/components/driver-comparison";
import { PageHeader } from "@/components/page-header";
import { PublicLink } from "@/components/public-link";
import { getDriverStandings, getDrivers, getEvents } from "@/lib/api";
import { seasonDataRevalidateSeconds } from "@/lib/cache-policy";
import { dashboardPageMetadata } from "@/lib/dashboard-metadata";
import { requireSeasonYear, type SeasonPageProps } from "@/lib/season";

export function generateStaticParams() {
  return seasonParams();
}

export const generateMetadata = async ({ params }: SeasonPageProps) =>
  dashboardPageMetadata("driverCompare", "/drivers/compare", requireSeasonYear((await params).year));

export default async function DriverComparePage({ params }: SeasonPageProps) {
  const year = requireSeasonYear((await params).year);
  const [events, t, tSeasons, tDrivers] = await Promise.all([
    getEvents(year), getTranslations("compare"),
    getTranslations("seasons"), getTranslations("drivers"),
  ]);
  const opts = { revalidate: seasonDataRevalidateSeconds(events) };
  const [catalog, standings] = await Promise.all([
    getDrivers(year, opts), getDriverStandings(undefined, year, opts),
  ]);
  return (
    <div className="space-y-6">
      <PublicLink href="/drivers" className="inline-flex items-center text-sm text-muted-foreground hover:text-foreground">
        ← {tDrivers("title")}
      </PublicLink>
      <PageHeader eyebrow={tSeasons("sideBySide")} title={t("compareDrivers")} description={t("compareDriversDesc")} />
      <ClientMessages sections={["drivers", "compare"]}>
        <Suspense fallback={<ComparisonLoading />}>
          <DriverComparison
            key={year}
            year={year}
            catalog={catalog.map(({ id, name, carNumber, team, photoUrl, raceClass }) =>
              ({ id, name, carNumber, team, photoUrl, raceClass }))}
            standings={standings.map(({ driverId, driverName, raceClass, position, points }) =>
              ({ driverId, driverName, raceClass, position, points }))}
          />
        </Suspense>
      </ClientMessages>
    </div>
  );
}
