import { carCardParams } from "@/lib/prerender";
import { ImageResponse } from "next/og";
import { notFound } from "next/navigation";
import { isCarSlug } from "@/lib/public-routing";
import { getCarModel, raceClassLabel } from "@/lib/api";
import { OgCard, OG_SIZE, OG_CONTENT_TYPE } from "@/lib/og-card";
import { loadOgResource } from "@/lib/og-data";
import { loadOgFonts } from "@/lib/og-fonts";

export const alt = "WEC Dashboard - Car";
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
// Share a single card across locales. Catalog updates expire it sooner.
export const dynamic = "force-static";
export const revalidate = 2419200;

export function generateStaticParams() {
  return carCardParams();
}

type Params = { slug: string };

export default async function Image({ params }: { params: Promise<Params> }) {
  const { slug } = await params;
  if (!isCarSlug(slug)) notFound();

  // Always render the latest season here. Crawlers never carry the
  // season cookie, so reading it only forced this route dynamic and
  // defeated CDN caching of the generated card.
  const car = await loadOgResource(() =>
    getCarModel(slug, null, { cardOnly: true }),
  );
  if (car === null) notFound();
  const fonts = await loadOgFonts();

  const primaryClass =
    car.teams.length > 0 ? raceClassLabel(car.teams[0].raceClass) : null;
  const debutPart = car.yearIntroduced ? `DEBUT ${car.yearIntroduced}` : null;
  const tagline = [
    primaryClass,
    car.manufacturer,
    car.engine,
    debutPart,
  ]
    .filter(Boolean)
    .join(" · ");

  return new ImageResponse(
    <OgCard title={car.name} tagline={tagline} />,
    { ...size, fonts },
  );
}
