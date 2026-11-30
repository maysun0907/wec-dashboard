import { publicImage } from "./public-image";

export function localDriverImage(id: number | null | undefined): string | null {
  return id ? publicImage("drivers", id) : null;
}
