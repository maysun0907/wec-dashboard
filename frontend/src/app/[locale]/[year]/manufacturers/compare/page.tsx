import { seasonParams } from "@/lib/prerender";
import { ClientMessages } from "@/i18n/client-messages";
import { Suspense } from "react";
import { getTranslations } from "next-intl/server";
import { ComparisonLoading } from "@/components/comparison-status";
import { ManufacturerComparison } from "@/components/manufacturer-comparison";
import { PageHeader } from "@/components/page-header";
import { PublicLink } from "@/components/public-link";
import { getEvents, getManufacturerProgression, getManufacturerStandings } from "@/lib/api";
import { seasonDataRevalidateSeconds } from "@/lib/cache-policy";
import { dashboardPageMetadata } from "@/lib/dashboard-metadata";
import { requireSeasonYear, type SeasonPageProps } from "@/lib/season";

export function generateStaticParams() {
  return seasonParams();
}

export const generateMetadata = async ({ params }: SeasonPageProps) =>
  dashboardPageMetadata("manufacturerCompare", "/manufacturers/compare", requireSeasonYear((await params).year));

export default async function ManufacturerComparePage({ params }: SeasonPageProps) {
  const year = requireSeasonYear((await params).year);
  const [events, t, tSeasons, tStandings] = await Promise.all([
    getEvents(year), getTranslations("compare"), getTranslations("seasons"), getTranslations("standings"),
  ]);
  const opts = { revalidate: seasonDataRevalidateSeconds(events) };
  const [standings, progression] = await Promise.all([
    getManufacturerStandings("HYPERCAR", year, opts),
    getManufacturerProgression("HYPERCAR", 20, year, opts),
  ]);
  return (
    <div className="space-y-6">
      <PublicLink href="/standings" className="inline-flex items-center text-sm text-muted-foreground hover:text-foreground">
        ← {tStandings("title")}
      </PublicLink>
      <PageHeader
        eyebrow={tSeasons("sideBySide")}
        title={t("compareManufacturers")}
        description={t("compareManufacturersHypercarDesc")}
      />
      <ClientMessages sections={["manufacturers", "compare"]}>
        <Suspense fallback={<ComparisonLoading />}>
          <ManufacturerComparison standings={standings} progression={progression} />
        </Suspense>
      </ClientMessages>
    </div>
  );
}
