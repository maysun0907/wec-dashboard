"use client";

import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ManufacturerComparePicker } from "@/components/manufacturer-compare-picker";
import { PublicLink } from "@/components/public-link";
import { ProgressionChart } from "@/components/deferred-charts";
import type { Series as ProgressionSeries } from "@/components/progression-chart";
import type { ManufacturerProgression, StandingManufacturer } from "@/lib/api";
import { MAX_ENTITIES, readToolIds } from "@/lib/tool-query";

export function ManufacturerComparison({ standings, progression }: {
  standings: StandingManufacturer[];
  progression: ManufacturerProgression[];
}) {
  const params = useSearchParams();
  const ids = readToolIds(params, "ids", MAX_ENTITIES) ??
    standings.slice(0, 3).map((s) => s.manufacturerId);

  const standingById = new Map(
    standings.map((s) => [s.manufacturerId, s] as const),
  );
  const progressionById = new Map(
    progression.map((p) => [p.manufacturerId, p] as const),
  );

  const selected = ids
    .map((id) => standingById.get(id))
    .filter((s): s is StandingManufacturer => s !== undefined);

  const series: ProgressionSeries[] = selected
    .map((s) => {
      const p = progressionById.get(s.manufacturerId);
      if (!p) return null;
      return {
        key: `m-${p.manufacturerId}`,
        label: p.manufacturerName,
        points: p.points,
      };
    })
    .filter((s): s is ProgressionSeries => s !== null);

  const t = useTranslations("compare");
  return (
    <>
      <ManufacturerComparePicker selected={selected} catalog={standings} />

      {selected.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            {t("pickAtLeastOneManufacturer")}
          </CardContent>
        </Card>
      ) : (
        <>
          <Card>
            <CardHeader>
              <CardTitle>{t("standingsSnapshot")}</CardTitle>
              <CardDescription>
                {t("standingsSnapshotSubtitle")}
              </CardDescription>
            </CardHeader>
            <CardContent className="px-0">
              <StatsTable rows={selected} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("championshipProgression")}</CardTitle>
              <CardDescription>
                {t("manufacturerProgressionSubtitle")}
              </CardDescription>
            </CardHeader>
            <CardContent className="pb-4">
              <ProgressionChart series={series} />
            </CardContent>
          </Card>
        </>
      )}
    </>
  );
}

function StatsTable({ rows }: { rows: StandingManufacturer[] }) {
  const t = useTranslations("compare");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-xs uppercase tracking-wider text-muted-foreground">
          <tr className="border-b border-border">
            <th className="px-4 py-2 text-left">{t("colManufacturer")}</th>
            <th className="px-2 py-2 text-right">{t("colChampPos")}</th>
            <th className="px-4 py-2 text-right">{t("colPoints")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => (
            <tr
              key={m.manufacturerId}
              className="border-b border-border/50 last:border-0"
            >
              <td className="px-4 py-2">
                <PublicLink
                  href={`/manufacturers/${m.manufacturerId}`}
                  className="font-medium hover:text-[var(--racing-red)]"
                >
                  {m.manufacturerName}
                </PublicLink>
              </td>
              <td className="px-2 py-2 text-right font-mono tabular-nums">
                P{m.position}
              </td>
              <td className="px-4 py-2 text-right font-mono tabular-nums">
                {m.points}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
