import { readdirSync } from "node:fs";
import { join } from "node:path";

const formats = {
  drivers: ["webp", "png", "jpg"],
  cars: ["png", "webp", "jpg"],
  circuits: ["svg"],
} as const;

/** Only public filenames enter the build, never their contents or a machine path. */
export function publicImages(publicDir: string) {
  const index: Record<string, string> = {};
  for (const [folder, extensions] of Object.entries(formats)) {
    const files = readdirSync(join(publicDir, folder), { withFileTypes: true })
      .filter((file) => file.isFile())
      .map((file) => file.name);
    for (const ext of extensions) {
      for (const file of files) {
        if (!file.endsWith(`.${ext}`)) continue;
        const key = `/${folder}/${file.slice(0, -(ext.length + 1))}`;
        index[key] ??= `/${folder}/${file}`;
      }
    }
  }
  return index;
}
