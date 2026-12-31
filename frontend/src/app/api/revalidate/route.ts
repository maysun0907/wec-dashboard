import { timingSafeEqual } from "node:crypto";
import { revalidateTag } from "next/cache";
import { parsePublicId } from "@/lib/public-routing";
import {
  CAREER_CACHE_TAG,
  PROFILE_CARD_CACHE_TAG,
  PROFILE_ROSTER_TAG,
  SEASONS_CACHE_TAG,
  SITEMAP_CACHE_TAG,
  catalogCacheTag,
  eventCacheTag,
  seasonCacheTag,
} from "@/lib/public-cache";

export const runtime = "nodejs";
export const maxDuration = 10;

const MAX_BODY_BYTES = 4096;
const MAX_SCOPES = 32;

function isYear(year: unknown): year is number {
  return typeof year === "number" && Number.isInteger(year) && year >= 2012 && year <= 2100;
}

function tagsFor(payload: unknown): Set<string> | null {
  if (!payload || typeof payload !== "object" || !("scopes" in payload)) return null;
  const { scopes } = payload;
  const latest = "latestYear" in payload ? payload.latestYear : null;
  if (latest !== null && !isYear(latest)) return null;
  if (!Array.isArray(scopes) || scopes.length < 1 || scopes.length > MAX_SCOPES) return null;

  const tags = new Set<string>();
  for (const scope of scopes) {
    if (scope === "sitemap") {
      tags.add(SITEMAP_CACHE_TAG);
      continue;
    }
    if (scope === "seasons") {
      tags.add(SEASONS_CACHE_TAG);
      tags.add(PROFILE_ROSTER_TAG);
      tags.add(PROFILE_CARD_CACHE_TAG);
      tags.add(catalogCacheTag());
      tags.add(seasonCacheTag());
      continue;
    }
    if (typeof scope !== "string") return null;
    const match = /^(event|catalog|season):([1-9]\d{0,9})$/.exec(scope);
    if (!match) return null;
    const [, kind, value] = match;
    const id = parsePublicId(value!);
    if (id === null) return null;
    switch (kind) {
      case "event":
        tags.add(eventCacheTag(id));
        break;
      case "catalog":
      case "season":
        if (!isYear(id)) return null;
        tags.add(CAREER_CACHE_TAG);
        tags.add(seasonCacheTag(id));
        if (id === latest) tags.add(seasonCacheTag());
        if (kind === "catalog") {
          tags.add(PROFILE_ROSTER_TAG);
          tags.add(PROFILE_CARD_CACHE_TAG);
          tags.add(catalogCacheTag(id));
          if (id === latest) tags.add(catalogCacheTag());
        }
    }
  }
  return tags;
}

async function boundedJson(request: Request): Promise<unknown> {
  const reader = request.body?.getReader();
  if (!reader) return null;
  const buffer = new Uint8Array(MAX_BODY_BYTES);
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (size + value.length > buffer.length) {
        void reader.cancel().catch(() => {});
        return null;
      }
      buffer.set(value, size);
      size += value.length;
    }
    return JSON.parse(new TextDecoder().decode(buffer.subarray(0, size)));
  } finally {
    reader.releaseLock();
  }
}

function empty(status: number): Response {
  return new Response(null, { status, headers: { "cache-control": "no-store" } });
}

export async function POST(request: Request): Promise<Response> {
  const secret = process.env.CACHE_REVALIDATION_SECRET;
  if (!secret || secret.length < 32) return empty(503);
  const expected = Buffer.from(`Bearer ${secret}`);
  const received = Buffer.from(request.headers.get("authorization") ?? "");
  if (received.length !== expected.length || !timingSafeEqual(received, expected)) {
    return empty(401);
  }
  const payload = await boundedJson(request).catch(() => null);
  const tags = tagsFor(payload);
  if (tags === null) return empty(400);
  for (const tag of tags) revalidateTag(tag, { expire: 0 });
  return empty(204);
}
