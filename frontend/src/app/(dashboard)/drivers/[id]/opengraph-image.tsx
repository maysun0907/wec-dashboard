import { profileCardParams } from "@/lib/prerender";
import { ImageResponse } from "next/og";
import { notFound } from "next/navigation";
import { parsePublicId } from "@/lib/public-routing";
import { getDriver, raceClassLabel } from "@/lib/api";
import { OgCard, OG_SIZE, OG_CONTENT_TYPE } from "@/lib/og-card";
import { loadOgResource } from "@/lib/og-data";
import { loadOgFonts } from "@/lib/og-fonts";

export const alt = "WEC Dashboard - Driver";
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
// Share a single card across locales. Catalog updates expire it sooner.
export const dynamic = "force-static";
export const revalidate = 2419200;

export function generateStaticParams() {
  return profileCardParams("drivers");
}

type Params = { id: string };

export default async function Image({ params }: { params: Promise<Params> }) {
  const { id } = await params;
  const publicId = parsePublicId(id);
  if (publicId === null) notFound();

  // Always render the latest season here. Crawlers never carry the
  // season cookie, so reading it only forced this route dynamic and
  // defeated CDN caching of the generated card.
  const driver = await loadOgResource(() =>
    getDriver(publicId, null, { cardOnly: true }),
  );
  if (driver === null) notFound();
  const fonts = await loadOgFonts();

  const teamPart = driver.team
    ? driver.carNumber
      ? `${driver.team} #${driver.carNumber}`
      : driver.team
    : driver.manufacturer ?? null;

  const classPart = driver.raceClass ? raceClassLabel(driver.raceClass) : null;
  const tagline = [
    "DRIVER",
    driver.nationality,
    classPart,
    teamPart,
  ]
    .filter(Boolean)
    .join(" · ");

  return new ImageResponse(
    <OgCard title={driver.name} tagline={tagline} />,
    { ...size, fonts },
  );
}
