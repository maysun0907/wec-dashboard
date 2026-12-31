import { profileCardParams } from "@/lib/prerender";
import { ImageResponse } from "next/og";
import { notFound } from "next/navigation";
import { parsePublicId } from "@/lib/public-routing";
import { getTeam, raceClassLabel, type RaceClass } from "@/lib/api";
import { OgCard, OG_SIZE, OG_CONTENT_TYPE } from "@/lib/og-card";
import { loadOgResource } from "@/lib/og-data";
import { loadOgFonts } from "@/lib/og-fonts";

export const alt = "WEC Dashboard - Team";
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
// Share a single card across locales. Catalog updates expire it sooner.
export const dynamic = "force-static";
export const revalidate = 2419200;

export function generateStaticParams() {
  return profileCardParams("teams");
}

type Params = { id: string };

export default async function Image({ params }: { params: Promise<Params> }) {
  const { id } = await params;
  const publicId = parsePublicId(id);
  if (publicId === null) notFound();

  // Always render the latest season here (the tagline falls back to
  // the newest season the team appears in). Crawlers never carry the
  // season cookie, so reading it only forced this route dynamic and
  // defeated CDN caching of the generated card.
  const year: number | null = null;
  const team = await loadOgResource(() =>
    getTeam(publicId, null, { cardOnly: true }),
  );
  if (team === null) notFound();
  const fonts = await loadOgFonts();

  const classes = Array.from(
    new Set<RaceClass>(team.cars.map((c) => c.raceClass)),
  ).map(raceClassLabel);
  const carCount = team.cars.length;
  const yearLabel =
    year ?? (team.seasons.length > 0
      ? Math.max(...team.seasons.map((s) => s.year))
      : null);

  const carsPart =
    carCount > 0 ? `${carCount} CAR${carCount === 1 ? "" : "S"}` : null;
  const tagline = [
    "TEAM",
    yearLabel ? String(yearLabel) : null,
    classes.length > 0 ? classes.join(" + ") : null,
    carsPart,
  ]
    .filter(Boolean)
    .join(" · ");

  return new ImageResponse(
    <OgCard title={team.name} tagline={tagline} />,
    { ...size, fonts },
  );
}
