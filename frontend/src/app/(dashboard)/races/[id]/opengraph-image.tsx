import { raceCardParams } from "@/lib/prerender";
import { ImageResponse } from "next/og";
import { notFound } from "next/navigation";
import { parsePublicId } from "@/lib/public-routing";
import { getEvent, getSessionResults, type RaceClass, raceClassLabel } from "@/lib/api";
import { OgCard, OG_SIZE, OG_CONTENT_TYPE } from "@/lib/og-card";
import { loadOgResource } from "@/lib/og-data";
import { loadOgFonts } from "@/lib/og-fonts";

export const alt = "WEC Dashboard - Race";
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
// Share a single card across locales. Data tags can expire it before the weekly fallback.
export const dynamic = "force-static";
export const revalidate = 604800;

export function generateStaticParams() {
  return raceCardParams();
}

type Params = { id: string };

export default async function Image({ params }: { params: Promise<Params> }) {
  const { id } = await params;
  const publicId = parsePublicId(id);
  if (publicId === null) notFound();

  const event = await loadOgResource(() =>
    getEvent(publicId, { revalidate }),
  );
  if (event === null) notFound();
  const fonts = await loadOgFonts();

  // A missing result set is optional, but a transient upstream error must
  // fail regeneration so ISR retains the previous successful card.
  let classes: RaceClass[] = [];
  const race = event.sessions?.find((s) => s.type?.toUpperCase() === "RACE");
  if (race) {
    const results = await loadOgResource(() =>
      getSessionResults(race.id, { eventId: event.id, eventYear: event.seasonYear, revalidate }),
    );
    if (results) {
      const set = new Set<RaceClass>();
      results.forEach((r) => set.add(r.raceClass));
      classes = Array.from(set);
    }
  }

  const year = event.dateStart ? event.dateStart.slice(0, 4) : null;
  const classPart =
    classes.length > 0
      ? classes.map(raceClassLabel).join(" + ")
      : null;
  const tagline = [
    `ROUND ${event.round}`,
    year,
    classPart,
    event.circuit.country,
  ]
    .filter(Boolean)
    .join(" · ");

  return new ImageResponse(
    <OgCard title={event.name} tagline={tagline} />,
    { ...size, fonts },
  );
}
