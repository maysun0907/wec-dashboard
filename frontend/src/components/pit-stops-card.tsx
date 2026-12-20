"use client";

import { useEffect, useId, useState } from "react";
import { useTranslations } from "next-intl";
import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ClassBadge } from "@/components/class-badge";
import { TeamLink } from "@/components/entity-link";
import { RaceClassFilter } from "@/components/race-class-filter";
import { getPitStops, RACE_CLASSES, type PitStop } from "@/lib/api";

function formatDuration(ms: number | null): string {
  if (ms == null) return "—";
  const totalSeconds = Math.round(ms / 100) / 10;
  if (totalSeconds < 60) return `${totalSeconds.toFixed(1)}s`;
  const m = Math.floor(totalSeconds / 60);
  const s = totalSeconds - m * 60;
  return `${m}m ${s.toFixed(1)}s`;
}

/** A normal WEC stop is 1m 10s – 1m 35s (refuel + tire + driver
 *  change). Anything past ~3 minutes almost always means a repair or
 *  FCY hold; tint those rows so they don't read like a normal stop. */
function durationTone(ms: number | null): string {
  if (ms == null) return "text-muted-foreground";
  const seconds = ms / 1000;
  if (seconds > 600) return "text-[var(--racing-red)]";
  if (seconds > 180) return "text-[var(--racing-yellow)]";
  return "";
}

export function PitStopsCard({
  sessionId,
  revision,
}: {
  sessionId: number;
  revision?: string | null;
}) {
  const t = useTranslations("raceDetail");
  const common = useTranslations("common");
  const panel = useId();
  const [open, setOpen] = useState(false);
  const [loaded, setLoaded] = useState<{ key: string; stops: PitStop[] | null }>();
  const key = `${sessionId}:${revision ?? ""}`;
  const stops = loaded?.key === key ? loaded.stops : undefined;

  // Keep a successful response across toggles, never across result revisions.
  useEffect(() => {
    if (!open || stops !== undefined) return;
    let cancelled = false;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15_000);
    getPitStops(sessionId, { signal: controller.signal, revision })
      .then((rows) => {
        if (!cancelled) setLoaded({ key, stops: rows });
      })
      .catch(() => {
        if (!cancelled) setLoaded({ key, stops: null });
      })
      .finally(() => window.clearTimeout(timeout));
    return () => {
      cancelled = true;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [open, stops, sessionId, revision, key]);

  return (
    <Card>
      <CardHeader className={open ? "" : "border-0 pb-0"}>
        <CardTitle as="h2">
          <button
            type="button" aria-expanded={open} aria-controls={panel}
            onClick={() => setOpen(!open)}
            className="flex w-full items-center justify-between text-left uppercase"
          >
            {t("pitStops")}
            <ChevronDown aria-hidden className={open ? "rotate-180" : ""} />
          </button>
        </CardTitle>
        {open && stops && stops.length > 0 && (
          <CardDescription>{t("pitStopsSubtitle", { count: stops.length })}</CardDescription>
        )}
      </CardHeader>
      <CardContent id={panel} hidden={!open} className="px-0">
        {open && (stops === undefined ? (
          <p className="px-4" role="status">{common("loading")}</p>
        ) : stops === null ? (
          <div role="alert" className="px-4">
            {t("resultsUnavailable")}{" "}
            <button className="underline" type="button" onClick={() => setLoaded(undefined)}>
              {common("tryAgain")}
            </button>
          </div>
        ) : stops.length === 0 ? (
          <p className="px-4" role="status">{common("notAvailable")}</p>
        ) : (
          <RaceClassFilter classes={RACE_CLASSES.filter((c) => stops.some((s) => s.raceClass === c))}>
            {(active) => (
              <PitStopTable key={active} stops={active === "ALL" ? stops : stops.filter((s) => s.raceClass === active)} />
            )}
          </RaceClassFilter>
        ))}
      </CardContent>
    </Card>
  );
}

const PAGE_SIZE = 50;

function PitStopTable({ stops }: { stops: PitStop[] }) {
  const t = useTranslations("raceDetail");
  const [page, setPage] = useState(0);
  const last = Math.ceil(stops.length / PAGE_SIZE) - 1;
  const current = Math.min(page, last);
  const start = current * PAGE_SIZE;
  const end = Math.min(start + PAGE_SIZE, stops.length);
  return (
    <>
      {last > 0 && (
        <div className="flex items-center justify-end gap-3 px-4">
          <button type="button" className="p-2 disabled:opacity-40" disabled={!current}
            aria-label={t("previousPage")} onClick={() => setPage(current - 1)}>
            <ChevronLeft size={18} aria-hidden />
          </button>
          <span className="tabular-nums" aria-live="polite">{start + 1}–{end} / {stops.length}</span>
          <button type="button" className="p-2 disabled:opacity-40" disabled={current === last}
            aria-label={t("nextPage")} onClick={() => setPage(current + 1)}>
            <ChevronRight size={18} aria-hidden />
          </button>
        </div>
      )}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-12 pl-4">{t("colLap")}</TableHead>
            <TableHead className="w-12">{t("colCar")}</TableHead>
            <TableHead>{t("colTeam")}</TableHead>
            <TableHead>{t("colRaceClass")}</TableHead>
            <TableHead className="pr-4 text-right">{t("colDuration")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {stops.slice(start, end).map((s, i) => (
            <TableRow
              key={`${s.lap}-${s.carNumber}-${i}`}
              data-race-class={s.raceClass}
            >
              <TableCell className="pl-4 font-mono tabular-nums">
                {s.lap}
              </TableCell>
              <TableCell className="font-mono tabular-nums">
                {s.carNumber}
              </TableCell>
              <TableCell className="truncate">
                <TeamLink id={s.teamId}>{s.team}</TeamLink>
              </TableCell>
              <TableCell>
                <ClassBadge raceClass={s.raceClass} />
              </TableCell>
              <TableCell
                className={
                  "pr-4 text-right font-mono tabular-nums " +
                  durationTone(s.durationMs)
                }
              >
                {formatDuration(s.durationMs)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </>
  );
}
