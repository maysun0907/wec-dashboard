import { localeParams } from "@/lib/prerender";
import { ClientMessages } from "@/i18n/client-messages";
import { Suspense } from "react";
import { getTranslations } from "next-intl/server";
import { ComparisonLoading } from "@/components/comparison-status";
import { PageHeader } from "@/components/page-header";
import { PublicLink } from "@/components/public-link";
import { SeasonComparison } from "@/components/season-comparison";
import { getSeasons } from "@/lib/api";
import { dashboardPageMetadata } from "@/lib/dashboard-metadata";

export function generateStaticParams() {
  return localeParams();
}

export const generateMetadata = () =>
  dashboardPageMetadata("seasonCompare", "/seasons/compare");

export default async function SeasonComparePage() {
  const [seasons, t, tStandings] = await Promise.all([
    getSeasons(), getTranslations("seasons"), getTranslations("standings"),
  ]);
  return (
    <div className="space-y-6">
      <PublicLink
        href="/standings"
        seasonYear={seasons[0]?.year}
        className="inline-flex items-center text-sm text-muted-foreground hover:text-foreground"
      >
        ← {tStandings("title")}
      </PublicLink>
      <PageHeader eyebrow={t("sideBySide")} title={t("compareSeasons")} description={t("compareSeasonsDesc")} />
      <ClientMessages sections={["seasons", "standings"]}>
        <Suspense fallback={<ComparisonLoading />}>
          <SeasonComparison seasons={seasons} />
        </Suspense>
      </ClientMessages>
    </div>
  );
}
