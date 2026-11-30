// Inlined by next.config at build time; no filesystem calls during a render.
const paths: Record<string, string> = JSON.parse(process.env.WEC_PUBLIC_IMAGE_INDEX!);

export function publicImage(folder: "cars" | "drivers" | "circuits", key: string | number) {
  return paths[`/${folder}/${key}`] ?? null;
}
