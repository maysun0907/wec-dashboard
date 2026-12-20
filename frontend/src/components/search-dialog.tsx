"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { track } from "@vercel/analytics";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  getCircuits,
  getDrivers,
  getTeams,
  type Circuit,
  type DriverEntry,
  type TeamEntry,
} from "@/lib/api";
import {
  buildPublicPath,
  localeOrDefault,
} from "@/lib/public-routing";

type Catalog = {
  drivers: DriverEntry[];
  teams: TeamEntry[];
  circuits: Circuit[];
};

function distinctById<T extends { id: number }>(rows: T[]): T[] {
  const seen = new Set<number>();
  return rows.filter(({ id }) => {
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

export default function SearchDialog({ year, open, setOpen }: {
  year: number;
  open: boolean;
  setOpen: (open: boolean) => void;
}) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [failed, setFailed] = useState(false);
  const router = useRouter();
  const locale = localeOrDefault(useLocale());
  const t = useTranslations("nav");

  useEffect(() => {
    if (!open || catalog) return;
    const controller = new AbortController();
    const opts = { signal: controller.signal };
    Promise.all([getDrivers(year, opts), getTeams(year, opts), getCircuits(year, opts)])
      .then(([drivers, teams, circuits]) => {
        if (!controller.signal.aborted) {
          setFailed(false);
          setCatalog({ drivers: distinctById(drivers), teams: distinctById(teams), circuits });
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [open, catalog, year]);

  function navigate(
    url: string,
    entityType: "driver" | "team" | "circuit",
  ) {
    track("Search Result Selected", { entity_type: entityType });
    setOpen(false);
    router.push(buildPublicPath(url, locale, year) ?? url);
  }

  return (
    <CommandDialog
      open={open}
      onOpenChange={setOpen}
      title={t("searchTitle")}
      description={t("searchPlaceholder")}
    >
      <CommandInput placeholder={t("searchPlaceholder")} />
      <CommandList>
        <CommandEmpty>
          {failed ? t("searchError") : catalog === null ? t("loading") : t("searchEmpty")}
        </CommandEmpty>
        {catalog && (
          <>
            <CommandGroup heading={t("drivers")}>
              {catalog.drivers.map((d) => (
                <CommandItem
                  key={`d-${d.id}`}
                  value={`driver ${d.name} ${d.team} ${d.carNumber}`}
                  onSelect={() => navigate(`/drivers/${d.id}`, "driver")}
                >
                  <span>{d.name}</span>
                  <span className="ml-auto text-xs text-muted-foreground">
                    #{d.carNumber} · {d.raceClass}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
            <CommandGroup heading={t("teams")}>
              {catalog.teams.map((tm) => (
                <CommandItem
                  key={`t-${tm.id}`}
                  value={`team ${tm.name} ${tm.manufacturer ?? ""}`}
                  onSelect={() => navigate(`/teams/${tm.id}`, "team")}
                >
                  <span>{tm.name}</span>
                  <span className="ml-auto text-xs text-muted-foreground">
                    {tm.manufacturer ?? "—"} · {tm.raceClass}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
            <CommandGroup heading={t("circuits")}>
              {catalog.circuits.map((c) => (
                <CommandItem
                  key={`c-${c.id}`}
                  value={`circuit ${c.name} ${c.country}`}
                  onSelect={() => navigate(`/circuits/${c.id}`, "circuit")}
                >
                  <span>{c.name}</span>
                  <span className="ml-auto text-xs text-muted-foreground">
                    {c.country !== "UNK" ? c.country : ""}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          </>
        )}
      </CommandList>
    </CommandDialog>
  );
}
