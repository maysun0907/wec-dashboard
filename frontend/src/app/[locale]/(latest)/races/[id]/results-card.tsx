"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ClassBadge } from "@/components/class-badge";
import { useTranslations } from "next-intl";
import { RaceClassFilter } from "@/components/race-class-filter";
import { Dash, DriverList, TeamLink } from "@/components/entity-link";
import { RACE_CLASSES, type SessionResult } from "@/lib/api";

// Send the classification once, rather than serializing every cell as
// a separate component. Next still renders the complete table into HTML.
export function ResultsCard({
  label,
  type,
  rows,
}: {
  label: string;
  type: string;
  rows: Pick<SessionResult,
    "position" | "classPosition" | "status" | "carNumber" | "teamId" | "team" |
    "driverRefs" | "drivers" | "raceClass" | "laps" | "bestLap" | "gap" |
    "topSpeedKph" | "pitStops" | "pointsAwarded"
  >[];
}) {
  const t = useTranslations("raceDetail");
  const isPractice = ["FP1", "FP2", "FP3", "FP4", "WARMUP"].includes(type);
  const isRace = type === "RACE";

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("resultsSuffix", { label })}</CardTitle>
      </CardHeader>
      <CardContent className="px-0">
        <RaceClassFilter classes={RACE_CLASSES.filter((raceClass) => rows.some((row) => row.raceClass === raceClass))}>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-12 pl-4">{t("colPos")}</TableHead>
                {isRace && (
                  <TableHead className="hidden w-14 sm:table-cell">
                    {t("colClassPos")}
                  </TableHead>
                )}
                <TableHead className="w-12">{t("colCar")}</TableHead>
                <TableHead>{t("colTeam")}</TableHead>
                <TableHead className="hidden md:table-cell">{t("colDrivers")}</TableHead>
                <TableHead className="w-16">{t("colRaceClass")}</TableHead>
                {isPractice && (
                  <>
                    <TableHead className="hidden w-24 text-right sm:table-cell">
                      {t("colBestLap")}
                    </TableHead>
                    <TableHead className="pr-4 w-20 text-right">{t("colGap")}</TableHead>
                  </>
                )}
                {isRace && (
                  <>
                    <TableHead className="hidden w-14 text-right lg:table-cell">
                      {t("colLaps")}
                    </TableHead>
                    <TableHead className="hidden w-24 text-right lg:table-cell">
                      {t("colBestLap")}
                    </TableHead>
                    <TableHead className="hidden w-16 text-right xl:table-cell">
                      {t("colTopSpeed")}
                    </TableHead>
                    <TableHead className="hidden w-12 text-right md:table-cell">
                      {t("colPit")}
                    </TableHead>
                    <TableHead className="hidden w-12 text-right sm:table-cell">
                      {t("colPts")}
                    </TableHead>
                    <TableHead className="pr-4 text-right">{t("colGap")}</TableHead>
                  </>
                )}
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((row) => (
                <TableRow key={`${row.position}-${row.carNumber}`} data-race-class={row.raceClass}>
                  <TableCell className="pl-4 font-mono tabular-nums">
                    {row.classPosition === 0 ? (row.status || "—") : row.position}
                  </TableCell>
                  {isRace && (
                    <TableCell className="hidden font-mono tabular-nums sm:table-cell">
                      {row.classPosition > 0 ? `P${row.classPosition}` : "—"}
                    </TableCell>
                  )}
                  <TableCell className="font-mono tabular-nums">
                    {row.carNumber}
                  </TableCell>
                  <TableCell className="font-medium">
                    <TeamLink id={row.teamId}>{row.team}</TeamLink>
                  </TableCell>
                  <TableCell className="hidden text-muted-foreground md:table-cell">
                    <DriverList refs={row.driverRefs} text={row.drivers} />
                  </TableCell>
                  <TableCell>
                    <ClassBadge raceClass={row.raceClass} />
                  </TableCell>
                  {isPractice && (
                    <>
                      <TableCell className="hidden text-right font-mono tabular-nums sm:table-cell">
                        {row.bestLap ?? <Dash />}
                      </TableCell>
                      <TableCell className="pr-4 text-right font-mono tabular-nums text-muted-foreground">
                        {row.gap ?? <Dash />}
                      </TableCell>
                    </>
                  )}
                  {isRace && (
                    <>
                      <TableCell className="hidden text-right font-mono tabular-nums text-muted-foreground lg:table-cell">
                        {row.laps ?? <Dash />}
                      </TableCell>
                      <TableCell className="hidden text-right font-mono tabular-nums text-muted-foreground lg:table-cell">
                        {row.bestLap ?? <Dash />}
                      </TableCell>
                      <TableCell className="hidden text-right font-mono tabular-nums text-muted-foreground xl:table-cell">
                        {row.topSpeedKph ? Math.round(row.topSpeedKph) : <Dash />}
                      </TableCell>
                      <TableCell className="hidden text-right font-mono tabular-nums text-muted-foreground md:table-cell">
                        {row.pitStops ?? <Dash />}
                      </TableCell>
                      <TableCell
                        className={
                          "hidden text-right font-mono tabular-nums sm:table-cell " +
                          (row.pointsAwarded > 0
                            ? "text-foreground"
                            : "text-muted-foreground")
                        }
                      >
                        {row.pointsAwarded > 0 ? row.pointsAwarded : <Dash />}
                      </TableCell>
                      <TableCell className="pr-4 text-right font-mono tabular-nums">
                        {row.position === 1 || !row.gap ? <Dash /> : row.gap}
                      </TableCell>
                    </>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </RaceClassFilter>
      </CardContent>
    </Card>
  );
}
