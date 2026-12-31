"use client";

import { useTransition } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { track } from "@vercel/analytics";
import { rememberSeason } from "@/lib/landing-preferences";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  localeOrDefault,
  parsePublicPath,
  switchSeasonInPublicHref,
} from "@/lib/public-routing";

const LATEST_VALUE = "latest";

type Props = {
  years: number[];
  /** Current pinned year, or null when the user is on "latest". */
  selected: number | null;
};

export function SeasonSwitcher({ years, selected }: Props) {
  const pathname = usePathname();
  const router = useRouter();
  const locale = localeOrDefault(useLocale());
  const t = useTranslations("common");
  const [pending, startTransition] = useTransition();
  // The canonical URL is authoritative for season-scoped navigation.
  const routed = parsePublicPath(pathname);
  const activeYear = routed ? routed.year : selected;
  const value = activeYear === null ? LATEST_VALUE : String(activeYear);

  if (years.length < 2) return null;
  const latest = years[0]!;

  function handleChange(next: string) {
    const year = next === LATEST_VALUE ? null : Number(next);
    startTransition(() => {
      rememberSeason(year);
      const destinationYear = year ?? latest;
      const currentHref = `${pathname}${window.location.search}${window.location.hash}`;
      const nextHref = switchSeasonInPublicHref(
        currentHref,
        locale,
        destinationYear,
      );
      track("Season Changed", { to: next });
      router.replace(nextHref, { scroll: false });
    });
  }

  return (
    <Select value={value} onValueChange={handleChange} disabled={pending}>
      <SelectTrigger
        className="h-8 w-[72px] gap-1 px-2 text-xs"
        aria-label={t("seasonLabel")}
        data-season-switcher
      >
        <SelectValue>{activeYear ?? latest}</SelectValue>
      </SelectTrigger>
      <SelectContent align="end">
        <SelectItem value={LATEST_VALUE}>{t("latest")} ({latest})</SelectItem>
        {years.map((year) => (
          <SelectItem key={year} value={String(year)}>
            {year}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
