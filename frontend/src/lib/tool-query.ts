import { parsePublicId } from "@/lib/public-routing";

export const MAX_ENTITIES = 5;
export const MAX_SEASONS = 3;

/** null means "use defaults"; a present but empty value means "pick none". */
export function readToolIds(params: URLSearchParams, name: string, max: number): number[] | null {
  if (!params.has(name)) return null;
  const ids = new Set<number>();
  for (const value of params.getAll(name)) {
    for (const part of value.split(",")) {
      const id = parsePublicId(part.trim());
      if (id !== null) ids.add(id);
      if (ids.size === max) return [...ids];
    }
  }
  return [...ids];
}

/** Next's History integration updates useSearchParams without an RSC fetch. */
export function writeToolQuery(
  values: Record<string, string | null>,
  mode: "push" | "replace" = "push",
) {
  const url = new URL(window.location.href);
  const previous = url.href;
  for (const [name, value] of Object.entries(values)) {
    if (value === null) url.searchParams.delete(name);
    else url.searchParams.set(name, value);
  }
  if (url.href !== previous) {
    window.history[mode === "push" ? "pushState" : "replaceState"](null, "", url.href);
  }
}
