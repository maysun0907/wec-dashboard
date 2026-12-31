import { profileCardParams } from "@/lib/prerender";
import { ImageResponse } from "next/og";
import { notFound } from "next/navigation";
import { parsePublicId } from "@/lib/public-routing";
import { getCircuit } from "@/lib/api";
import { OgCard, OG_SIZE, OG_CONTENT_TYPE } from "@/lib/og-card";
import { loadOgResource } from "@/lib/og-data";
import { loadOgFonts } from "@/lib/og-fonts";

export const alt = "WEC Dashboard - Circuit";
export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
// Share a single card across locales. Catalog updates expire it sooner.
export const dynamic = "force-static";
export const revalidate = 2419200;

export function generateStaticParams() {
  return profileCardParams("circuits");
}

type Params = { id: string };

export default async function Image({ params }: { params: Promise<Params> }) {
  const { id } = await params;
  const publicId = parsePublicId(id);
  if (publicId === null) notFound();

  const circuit = await loadOgResource(() =>
    getCircuit(publicId, { cardOnly: true }),
  );
  if (circuit === null) notFound();
  const fonts = await loadOgFonts();

  const lengthPart = circuit.lengthKm
    ? `${circuit.lengthKm.toFixed(3)} KM`
    : null;
  const racesPart =
    circuit.events.length > 0
      ? `${circuit.events.length} WEC RACE${circuit.events.length === 1 ? "" : "S"}`
      : null;
  const tagline = ["CIRCUIT", circuit.country, lengthPart, racesPart]
    .filter(Boolean)
    .join(" · ");

  return new ImageResponse(
    <OgCard title={circuit.name} tagline={tagline} />,
    { ...size, fonts },
  );
}
