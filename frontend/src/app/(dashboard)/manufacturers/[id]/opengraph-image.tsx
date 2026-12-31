import { profileCardParams } from "@/lib/prerender";
import { ImageResponse } from "next/og";
import { notFound } from "next/navigation";
import { parsePublicId } from "@/lib/public-routing";
import { getManufacturer } from "@/lib/api";
import { OgCard, OG_SIZE, OG_CONTENT_TYPE } from "@/lib/og-card";
import { loadOgResource } from "@/lib/og-data";
import { loadOgFonts } from "@/lib/og-fonts";

export const alt = "WEC Dashboard - Manufacturer";
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
// Share a single card across locales. Catalog updates expire it sooner.
export const dynamic = "force-static";
export const revalidate = 2419200;

export function generateStaticParams() {
  return profileCardParams("manufacturers");
}

type Params = { id: string };

export default async function Image({ params }: { params: Promise<Params> }) {
  const { id } = await params;
  const publicId = parsePublicId(id);
  if (publicId === null) notFound();

  // Always render the latest season here. Crawlers never carry the
  // season cookie, so reading it only forced this route dynamic and
  // defeated CDN caching of the generated card.
  const manuf = await loadOgResource(() =>
    getManufacturer(publicId, null, { cardOnly: true }),
  );
  if (manuf === null) notFound();
  const fonts = await loadOgFonts();

  const teamCount = new Set(manuf.cars.map((c) => c.teamId)).size;
  const carCount = manuf.cars.length;
  const teamsPart =
    teamCount > 0 ? `${teamCount} TEAM${teamCount === 1 ? "" : "S"}` : null;
  const carsPart =
    carCount > 0 ? `${carCount} CAR${carCount === 1 ? "" : "S"}` : null;

  const tagline = [
    "MANUFACTURER",
    manuf.country,
    teamsPart,
    carsPart,
  ]
    .filter(Boolean)
    .join(" · ");

  return new ImageResponse(
    <OgCard title={manuf.name} tagline={tagline} />,
    { ...size, fonts },
  );
}
