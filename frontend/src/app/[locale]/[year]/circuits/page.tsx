import { seasonParams } from "@/lib/prerender";
import { CalendarDate } from "@/components/calendar-date";
import Image from "next/image";
import { getLocale, getTranslations } from "next-intl/server";
import { localizeCircuit, localizeEvent } from "@/lib/locale-names";
import { isLocale } from "@/i18n/config";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Flag } from "@/components/flag";
import { PageHeader } from "@/components/page-header";
import { PublicLink } from "@/components/public-link";
import { circuitLayoutImage } from "@/lib/circuit-image";
import {
  eventStatus,
  getCircuits,
  getEvents,
  type EventStatus,
} from "@/lib/api";
import { requireSeasonYear, type SeasonPageProps } from "@/lib/season";
import { dashboardPageMetadata } from "@/lib/dashboard-metadata";

export function generateStaticParams() {
  return seasonParams();
}

export const generateMetadata = async ({ params }: SeasonPageProps) =>
  dashboardPageMetadata("circuits", "/circuits", requireSeasonYear((await params).year));

export default async function CircuitsPage({ params }: SeasonPageProps) {
  const year = requireSeasonYear((await params).year);
  const [circuitsRaw, eventsRaw] = await Promise.all([
    getCircuits(year),
    getEvents(year),
  ]);
  const rawLocale = await getLocale();
  const locale = isLocale(rawLocale) ? rawLocale : "en";
  const circuits = circuitsRaw.map((c) => ({ ...localizeCircuit(c, locale), layout: circuitLayoutImage(c) }));
  const events = eventsRaw.map((e) => localizeEvent(e, locale));
  // One round per circuit per season — index for O(1) card lookups.
  const roundByCircuit = new Map(events.map((e) => [e.circuit.id, e]));
  const today = new Date();
  const t = await getTranslations("circuits");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t("eyebrow")}
        title={t("title")}
        description={t("description", { count: circuits.length })}
      />

      <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3">
        {circuits.map((c) => {
          const ev = roundByCircuit.get(c.id);
          const status: EventStatus | null = ev ? eventStatus(ev, today) : null;
          const layoutSvg = c.layout;
          return (
            <PublicLink
              key={c.id}
              href={`/circuits/${c.id}`}
              className="group block [&_[data-slot=card]]:transition-all [&_[data-slot=card]]:duration-200 hover:[&_[data-slot=card]]:-translate-y-0.5 hover:[&_[data-slot=card]]:border-[var(--racing-red)]/65"
            >
              <Card>
                <CardHeader>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-1">
                      <CardTitle className="truncate">{c.name}</CardTitle>
                      <CardDescription>
                        <Flag code={c.country} />
                      </CardDescription>
                    </div>
                    {ev && (
                      <span
                        className={
                          "shrink-0 rounded-sm border px-2 py-1 text-center font-heading text-xs font-bold uppercase tracking-wider " +
                          (status === "live"
                            ? "border-[var(--racing-red)]/60 bg-[var(--racing-red)]/10 text-[var(--racing-red)]"
                            : status === "completed"
                            ? "border-border/60 bg-secondary/40 text-muted-foreground"
                            : "border-border bg-secondary/40 text-foreground")
                        }
                      >
                        R{ev.round}
                      </span>
                    )}
                  </div>
                </CardHeader>
                <CardContent>
                  <div className="flex gap-3">
                    {layoutSvg && (
                      <div className="relative hidden h-20 w-28 shrink-0 border border-border/55 bg-black/20 p-2 sm:block">
                        <Image
                          src={layoutSvg}
                          alt=""
                          fill
                          sizes="112px"
                          className={`object-contain p-2 opacity-80 ${layoutSvg.startsWith("/circuits/") ? "[filter:brightness(0)_invert(1)]" : ""}`}
                        />
                      </div>
                    )}
                  <dl className="grid flex-1 grid-cols-2 gap-x-2 gap-y-2 text-sm">
                    {c.lengthKm > 0 && (
                      <>
                        <dt className="text-muted-foreground">{t("length")}</dt>
                        <dd className="text-right font-mono tabular-nums">
                          {c.lengthKm.toFixed(3)} km
                        </dd>
                      </>
                    )}
                    {c.lapRecord && (
                      <>
                        <dt className="text-muted-foreground">{t("lapRecord")}</dt>
                        <dd className="text-right font-mono tabular-nums">
                          {c.lapRecord}
                        </dd>
                      </>
                    )}
                    {ev && (
                      <>
                        <dt className="text-muted-foreground">{t("raceDay")}</dt>
                        <dd className="text-right font-mono tabular-nums">
                          <CalendarDate iso={ev.dateStart} style="medium" />
                        </dd>
                      </>
                    )}
                  </dl>
                  </div>
                </CardContent>
              </Card>
            </PublicLink>
          );
        })}
      </div>
    </div>
  );
}
