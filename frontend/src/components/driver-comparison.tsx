"use client";

import { useCallback, useMemo } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { positionSummary } from "@/lib/result-position";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DriverComparePicker, type PickerDriver } from "@/components/driver-compare-picker";
import type { FormSeries } from "@/components/form-compare-chart";
import { PublicLink } from "@/components/public-link";
import { ComparisonStatus } from "@/components/comparison-status";
import { useComparisonRows } from "@/components/use-comparison-rows";
import { FormCompareChart, ProgressionChart } from "@/components/deferred-charts";
import type { Series as ProgressionSeries } from "@/components/progression-chart";
import {
  getDriverComparison,
  RACE_CLASSES,
  type DriverDetail,
  type DriverResult,
  type RaceClass,
  type StandingDriver,
} from "@/lib/api";
import { MAX_ENTITIES, readToolIds } from "@/lib/tool-query";

type ComparedDriver = Pick<DriverDetail, "id" | "name" | "carNumber" | "photoUrl" | "standing" | "results">;

export function DriverComparison({ year, catalog, standings }: {
  year: number;
  catalog: PickerDriver[];
  standings: Pick<StandingDriver, "driverId" | "driverName" | "raceClass" | "position" | "points">[];
}) {
  const params = useSearchParams();
  const available = RACE_CLASSES.filter((cls) =>
    catalog.some((driver) => driver.raceClass === cls) ||
    standings.some((driver) => driver.raceClass === cls),
  );
  const requestedIds = useMemo(() => readToolIds(params, "ids", MAX_ENTITIES), [params]);
  const first = requestedIds?.[0];
  const inferred = catalog.find((driver) => driver.id === first)?.raceClass ??
    standings.find((driver) => driver.driverId === first)?.raceClass;
  const raceClass = available.find((cls) => cls === params.get("class")) ??
    available.find((cls) => cls === inferred) ?? available[0] ?? "HYPERCAR";
  const { keys, picks } = useMemo(() => {
    const entries = new Map(catalog.filter((d) => d.raceClass === raceClass).map((d) => [d.id, d]));
    const leaders = standings.filter((row) => row.raceClass === raceClass);
    const standingById = new Map(leaders.map((row) => [row.driverId, row]));
    const ids = requestedIds ??
      [...new Set(leaders.map((row) => row.driverId))].slice(0, 3);
    const picks = ids.flatMap((id) => {
      const entry = entries.get(id);
      const standing = standingById.get(id) ?? null;
      const name = entry?.name ?? standing?.driverName;
      return name ? [{ id, name, standing, carNumber: entry?.carNumber ?? null, photoUrl: entry?.photoUrl ?? null }] : [];
    });
    return { keys: picks.map(({ id }) => `${raceClass}:${id}`), picks };
  }, [catalog, raceClass, requestedIds, standings]);
  const load = useCallback(async (key: string, signal: AbortSignal) => {
    const [cls, id] = key.split(":");
    return { id: Number(id), results: await getDriverComparison(Number(id), cls as RaceClass, year, signal) };
  }, [year]);
  const state = useComparisonRows(keys, load);
  const byId = new Map<number, DriverResult[]>(state.rows.map((row) => [row.id, row.results]));
  const selected: ComparedDriver[] = picks.flatMap((driver) => {
    const results = byId.get(driver.id);
    return results ? [{ ...driver, results }] : [];
  });

  const formSeries: FormSeries[] = selected.map((d) => ({
    key: `d-${d.id}`,
    label: d.name,
    points: d.results.map((r) => ({
      round: r.round,
      classPosition: r.classPosition,
    })),
  }));

  const progressionSeries: ProgressionSeries[] = selected.map((d) => {
    let cumulative = 0;
    const points = d.results
      .slice()
      .sort((a, b) => a.round - b.round)
      .map((r) => {
        cumulative += r.pointsAwarded;
        return { round: r.round, cumulativePoints: cumulative };
      });
    return { key: `d-${d.id}`, label: d.name, points };
  });

  const t = useTranslations("compare");
  return (
    <>
      <DriverComparePicker
        selected={picks}
        catalog={catalog}
        available={available}
        raceClass={raceClass}
      />
      <ComparisonStatus {...state} />

      {picks.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            {t("pickAtLeastOneDriver")}
          </CardContent>
        </Card>
      ) : selected.length > 0 ? (
        <>
          <Card>
            <CardHeader>
              <CardTitle>{t("stats")}</CardTitle>
              <CardDescription>
                {t("statsSubtitle", { raceClass })}
              </CardDescription>
            </CardHeader>
            <CardContent className="px-0">
              <StatsTable drivers={selected} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("form")}</CardTitle>
              <CardDescription>
                {t("formSubtitle")}
              </CardDescription>
            </CardHeader>
            <CardContent className="pb-4">
              <FormCompareChart series={formSeries} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("championshipProgression")}</CardTitle>
              <CardDescription>
                {t("championshipProgressionSubtitle")}
              </CardDescription>
            </CardHeader>
            <CardContent className="pb-4">
              <ProgressionChart series={progressionSeries} />
            </CardContent>
          </Card>

          {selected.length >= 2 && (
            <Card>
              <CardHeader>
                <CardTitle>{t("headToHead")}</CardTitle>
                <CardDescription>
                  {selected.length === 2
                    ? t("headToHeadPair")
                    : t("headToHeadMatrix")}
                </CardDescription>
              </CardHeader>
              <CardContent className="px-0">
                {selected.length === 2 ? (
                  <HeadToHeadRounds drivers={selected} />
                ) : (
                  <HeadToHeadMatrix drivers={selected} />
                )}
              </CardContent>
            </Card>
          )}
        </>
      ) : null}
    </>
  );
}

function StatsTable({ drivers }: { drivers: ComparedDriver[] }) {
  const t = useTranslations("compare");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-xs uppercase tracking-wider text-muted-foreground">
          <tr className="border-b border-border">
            <th className="px-4 py-2 text-left">{t("colDriver")}</th>
            <th className="px-2 py-2 text-right">{t("colChampPos")}</th>
            <th className="px-2 py-2 text-right">{t("colPoints")}</th>
            <th className="px-2 py-2 text-right">{t("colRaces")}</th>
            <th className="px-2 py-2 text-right">{t("colBest")}</th>
            <th className="px-4 py-2 text-right">{t("colAvg")}</th>
          </tr>
        </thead>
        <tbody>
          {drivers.map((d) => {
            const races = d.results.length;
            const { best, average: avg } = positionSummary(d.results);
            return (
              <tr key={d.id} className="border-b border-border/50 last:border-0">
                <td className="px-4 py-2 font-medium">
                  <PublicLink
                    href={`/drivers/${d.id}`}
                    className="hover:text-[var(--racing-red)]"
                  >
                    {d.name}
                  </PublicLink>
                </td>
                <td className="px-2 py-2 text-right font-mono tabular-nums">
                  {d.standing ? `P${d.standing.position}` : "—"}
                </td>
                <td className="px-2 py-2 text-right font-mono tabular-nums">
                  {d.standing?.points ?? "—"}
                </td>
                <td className="px-2 py-2 text-right font-mono tabular-nums">
                  {races}
                </td>
                <td className="px-2 py-2 text-right font-mono tabular-nums">
                  {best !== null ? `P${best}` : "—"}
                </td>
                <td className="px-4 py-2 text-right font-mono tabular-nums">
                  {avg !== null ? avg.toFixed(1) : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

type ClassPosByRound = Map<number, number>;

function classPosByRound(d: ComparedDriver): ClassPosByRound {
  const m = new Map<number, number>();
  for (const r of d.results) if (r.classPosition > 0) m.set(r.round, r.classPosition);
  return m;
}

function HeadToHeadRounds({ drivers }: { drivers: ComparedDriver[] }) {
  const t = useTranslations("compare");
  const [a, b] = drivers;
  if (!a || !b) return null;
  const aMap = classPosByRound(a);
  const bMap = classPosByRound(b);
  const rounds = Array.from(new Set([...aMap.keys(), ...bMap.keys()])).sort(
    (x, y) => x - y,
  );

  let aWins = 0;
  let bWins = 0;
  let ties = 0;
  for (const r of rounds) {
    const av = aMap.get(r);
    const bv = bMap.get(r);
    if (av === undefined || bv === undefined) continue;
    if (av < bv) aWins++;
    else if (bv < av) bWins++;
    else ties++;
  }
  const both = aWins + bWins + ties;

  return (
    <div>
      <div className="border-b border-border bg-secondary/30 px-4 py-2 text-xs uppercase tracking-wider text-muted-foreground">
        <span className="font-mono text-foreground">{aWins}</span>
        <span> · </span>
        <span className="font-medium text-foreground">{a.name}</span>
        <span className="mx-3">{t("vs")}</span>
        <span className="font-medium text-foreground">{b.name}</span>
        <span> · </span>
        <span className="font-mono text-foreground">{bWins}</span>
        {ties > 0 && (
          <span className="ml-3 text-muted-foreground">
            {t("tiedSharedRounds", { ties, both })}
          </span>
        )}
      </div>
      <table className="w-full text-sm">
        <thead className="text-xs uppercase tracking-wider text-muted-foreground">
          <tr className="border-b border-border">
            <th className="w-16 px-4 py-2 text-left">{t("colRound")}</th>
            <th className="py-2 text-right">{a.name}</th>
            <th className="w-12 py-2 text-center">{t("vs")}</th>
            <th className="py-2 text-left">{b.name}</th>
            <th className="w-20 px-4 py-2 text-right">{t("colEdge")}</th>
          </tr>
        </thead>
        <tbody>
          {rounds.map((r) => {
            const av = aMap.get(r);
            const bv = bMap.get(r);
            const winner =
              av !== undefined && bv !== undefined
                ? av < bv
                  ? "a"
                  : bv < av
                    ? "b"
                    : "tie"
                : null;
            return (
              <tr key={r} className="border-b border-border/50 last:border-0">
                <td className="px-4 py-2 font-mono tabular-nums text-muted-foreground">
                  R{r}
                </td>
                <td
                  className={
                    "py-2 text-right font-mono tabular-nums " +
                    (winner === "a"
                      ? "font-semibold text-[var(--racing-yellow)]"
                      : "")
                  }
                >
                  {av !== undefined ? `P${av}` : "—"}
                </td>
                <td className="py-2 text-center text-xs text-muted-foreground">
                  {t("vs")}
                </td>
                <td
                  className={
                    "py-2 font-mono tabular-nums " +
                    (winner === "b"
                      ? "font-semibold text-[var(--racing-yellow)]"
                      : "")
                  }
                >
                  {bv !== undefined ? `P${bv}` : "—"}
                </td>
                <td className="px-4 py-2 text-right font-mono tabular-nums">
                  {winner === "tie"
                    ? t("tie")
                    : winner !== null
                      ? `+${Math.abs((av ?? 0) - (bv ?? 0))}`
                      : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function HeadToHeadMatrix({ drivers }: { drivers: ComparedDriver[] }) {
  const t = useTranslations("compare");
  const maps = drivers.map(classPosByRound);
  // wins[i][j] = number of rounds driver i beat driver j (lower class pos)
  const wins: number[][] = drivers.map(() => drivers.map(() => 0));
  for (let i = 0; i < drivers.length; i++) {
    for (let j = 0; j < drivers.length; j++) {
      if (i === j) continue;
      for (const [r, pi] of maps[i]!) {
        const pj = maps[j]!.get(r);
        if (pj !== undefined && pi < pj) wins[i]![j] = (wins[i]![j] ?? 0) + 1;
      }
    }
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-xs uppercase tracking-wider text-muted-foreground">
          <tr className="border-b border-border">
            <th className="px-4 py-2 text-left">{t("colDriver")}</th>
            {drivers.map((d) => (
              <th key={d.id} className="px-2 py-2 text-center font-medium">
                {d.name.split(" ").slice(-1)[0]}
              </th>
            ))}
            <th className="px-4 py-2 text-right">{t("colTotal")}</th>
          </tr>
        </thead>
        <tbody>
          {drivers.map((d, i) => {
            const total = wins[i]!.reduce((s, n) => s + n, 0);
            return (
              <tr key={d.id} className="border-b border-border/50 last:border-0">
                <td className="px-4 py-2 font-medium">
                  <PublicLink
                    href={`/drivers/${d.id}`}
                    className="hover:text-[var(--racing-red)]"
                  >
                    {d.name}
                  </PublicLink>
                </td>
                {drivers.map((_, j) => (
                  <td
                    key={j}
                    className={
                      "px-2 py-2 text-center font-mono tabular-nums " +
                      (i === j ? "text-muted-foreground/40" : "")
                    }
                  >
                    {i === j ? "—" : wins[i]![j]}
                  </td>
                ))}
                <td className="px-4 py-2 text-right font-mono tabular-nums">
                  {total}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
