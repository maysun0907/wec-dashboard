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

export const generateMetadata = async ({ params }: SeasonPageProps) =>
  dashboardPageMetadata("driverCompare", "/drivers/compare", requireSeasonYear((await params).year));

export default async function DriverComparePage({ params }: SeasonPageProps) {
  const year = requireSeasonYear((await params).year);
  const [events, catalog, t, tSeasons, tDrivers] = await Promise.all([
    getEvents(year), getDrivers(year), getTranslations("compare"),
    getTranslations("seasons"), getTranslations("drivers"),
  ]);
  const standings = await getDriverStandings(undefined, year, {
    revalidate: seasonDataRevalidateSeconds(events),
  });
  return (
    <div className="space-y-6">
      <PublicLink href="/drivers" className="inline-flex items-center text-sm text-muted-foreground hover:text-foreground">
        ← {tDrivers("title")}
      </PublicLink>
      <PageHeader eyebrow={tSeasons("sideBySide")} title={t("compareDrivers")} description={t("compareDriversDesc")} />
      <Suspense fallback={<ComparisonLoading />}>
        <DriverComparison key={year} year={year} catalog={catalog} standings={standings} />
      </Suspense>
    </div>
  );
}
