import { publicImage } from "./public-image";

export function localCarImage(slug: string): string | null {
  return publicImage("cars", slug);
}
