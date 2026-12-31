export const seasonCacheTag = (year?: number | null) => `wec:season:${year ?? "latest"}`;
export const catalogCacheTag = (year?: number | null) => `wec:catalog:${year ?? "latest"}`;
export const eventCacheTag = (id: number) => `wec:event:${id}`;
export const SEASONS_CACHE_TAG = "wec:seasons";
export const CAREER_CACHE_TAG = "wec:career";
export const PROFILE_ROSTER_TAG = "wec:profile-roster";
export const SITEMAP_CACHE_TAG = "wec:sitemap";
export const PROFILE_CARD_CACHE_TAG = "wec:profile-cards";
