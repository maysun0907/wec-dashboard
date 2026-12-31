import { seasonParams } from "@/lib/prerender";
import { ClientMessages } from "@/i18n/client-messages";
import { getTranslations } from "next-intl/server";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DriversTableFilter } from "@/components/drivers-table-filter";
import { PageHeader } from "@/components/page-header";
import { PublicLink } from "@/components/public-link";
import { localDriverImage } from "@/lib/driver-image";
import {
  RACE_CLASSES,
  getDrivers,
  raceClassLabel,
  type DriverEntry,
  type RaceClass,
} from "@/lib/api";
import { requireSeasonYear, type SeasonPageProps } from "@/lib/season";
import { dashboardPageMetadata } from "@/lib/dashboard-metadata";

export function generateStaticParams() {
  return seasonParams();
}

export const generateMetadata = async ({ params }: SeasonPageProps) =>
  dashboardPageMetadata("drivers", "/drivers", requireSeasonYear((await params).year));

function groupByClass(
  drivers: DriverEntry[],
): Record<RaceClass, DriverEntry[]> {
  const out: Record<RaceClass, DriverEntry[]> = {
    HYPERCAR: [],
    LMP1: [],
    LMP2: [],
    LMGT3: [],
    LMGTE_PRO: [],
    LMGTE_AM: [],
  };
  for (const d of drivers) {
    if (out[d.raceClass]) out[d.raceClass].push(d);
  }
  return out;
}

export default async function DriversPage({ params }: SeasonPageProps) {
  const year = requireSeasonYear((await params).year);
  const seasonYear = year ?? new Date().getUTCFullYear();
  const driversRaw = await getDrivers(year);
  // Apply the public/drivers/{id}.* override server-side so the client
  // table filter doesn't need to import node:fs.
  const drivers = driversRaw.map((d) => ({
    ...d,
    photoUrl: localDriverImage(d.id) ?? d.photoUrl,
  }));
  const byClass = groupByClass(drivers);
  const presentClasses = RACE_CLASSES.filter((c) => byClass[c].length > 0);
  const defaultTab = presentClasses[0] ?? "HYPERCAR";
  const t = await getTranslations("drivers");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <PageHeader
          eyebrow={t("eyebrow", { year: year ?? 2026 })}
          title={t("title")}
          description={t("description", { count: drivers.length })}
        />
        <PublicLink
          href="/drivers/compare"
          seasonYear={seasonYear}
          className="inline-flex items-center rounded-md border border-border bg-secondary/40 px-3 py-1.5 text-sm font-medium hover:bg-secondary"
        >
          {t("compare")} →
        </PublicLink>
      </div>

      <ClientMessages sections={["drivers"]}>
        <Tabs defaultValue={defaultTab}>
          <TabsList>
            {presentClasses.map((c) => (
              <TabsTrigger key={c} value={c}>
                {raceClassLabel(c)} · {byClass[c].length}
              </TabsTrigger>
            ))}
          </TabsList>
          {presentClasses.map((c) => (
            <TabsContent key={c} value={c} className="mt-4">
              <Card>
                <CardHeader>
                  <CardTitle>{t("entriesHeading")}</CardTitle>
                </CardHeader>
                <CardContent className="px-0">
                  <DriversTableFilter drivers={byClass[c]} />
                </CardContent>
              </Card>
            </TabsContent>
          ))}
        </Tabs>
      </ClientMessages>
    </div>
  );
}
