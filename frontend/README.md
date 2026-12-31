# Frontend

Next.js 16 (App Router) + Tailwind v4 + shadcn/ui + Recharts. SSR by
default; client components only where interaction is needed.

## Setup

```sh
npm install
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm run dev   # http://localhost:3000
```

| Var | Default | Notes |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend base URL. Set the Railway URL in Vercel for prod. |
| `NEXT_PUBLIC_SITE_URL` | `https://www.wecdash.com` in production | Optional override for canonicals, sitemap, robots and structured data. |
| `CACHE_REVALIDATION_SECRET` | *(disabled)* | Server-only secret shared with the Railway cron for targeted cache invalidation. |

## Scripts

```sh
npm run dev          # turbopack dev server
npm run build        # production build
npm start            # serve production build
npm run lint         # eslint
npm test             # vitest run
npm run test:watch   # vitest in watch mode
```

## Project layout

```
frontend/
├── public/
│   ├── cars/        # Car-model images, slug-keyed (.webp/.png/.jpg)
│   ├── circuits/    # Track-layout SVGs, ISO-3 country code keyed
│   ├── drivers/     # Optional driver-photo overrides, by driver id
│   └── *.svg
├── src/
│   ├── app/
│   │   ├── (dashboard)/     # Compatibility share-image routes
│   │   ├── [locale]/
│   │   │   ├── [year]/     # Season home, standings, rosters and cars
│   │   │   ├── (latest)/   # Race and entity details, live, rules and stats
│   │   │   └── error.tsx              # In-tree error boundary
│   │   └── global-error.tsx           # Root crash fallback
│   ├── components/          # Shared UI + feature cards
│   └── lib/
│       ├── api.ts           # Typed API client + helpers
│       ├── car-image.ts     # Lookup in build-time public image index
│       ├── circuit-image.ts # Circuit layout selection
│       ├── driver-image.ts  # Optional local driver portrait
│       └── season.ts        # Validate season keys from the public URL
└── vitest.config.ts
```

## Adding a car / circuit / driver image

All three use named files in the public image index; no page code changes are needed.

| Folder | Filename convention | Source |
| --- | --- | --- |
| `public/cars/{slug}.{webp,png,jpg}` | model slug from `/api/v1/cars` | press kits, see `backend/app/data/car_image_sources.md` |
| `public/circuits/{iso3}.svg` | lowercase ISO-3 country code | Wikimedia Commons (CC-BY-SA), one circuit per country in WEC |
| `public/drivers/{driver_id}.{jpg,webp,png}` | numeric id from `/api/v1/drivers` | only needed when the Wikipedia thumbnail is missing or low quality |

Next indexes these public filenames when starting development or building.
Restart the dev server after adding an override; deployed renders don't
access the filesystem to resolve missing photos.

Slug lookup:
```sh
curl https://wec-dashboard-production.up.railway.app/api/v1/cars?year=2026 \
  | jq -r '.[] | "\(.slug) — \(.name)"'
```

## Conventions

- **Server components by default.** Only add `"use client"` when you
  need state, hover, or browser APIs.
- **API client is typed.** Use `lib/cache-policy.ts` for race-aware
  fallback TTLs (one minute around race week, one hour between rounds
  and during appeals, one day for older results). Use the matching
  event or season cache tag for data that changes during collection.
  Comparison selections use the History API, with on-demand reads of
  missing rows from Railway.
- Wrapped-season summaries are shared across locales using the URL's season
  key; translate event names only for display. Discovery reads one ID/slug
  inventory from `/api/v1/seasons/sitemap`, with its own notification tag and
  daily fallback. Race results and standings keep their own freshness windows.
- Public production builds outside race week use the same inventory to warm
  up to 16 seasons and 25 car pages per season per language. Social images
  are keyed by entity, not language or year. New or over-budget URLs still
  work through on-demand generation. Do not enable warmup on previews.
- The image cache rule is limited to local files (one day in the browser).
  Page refreshes still use the data tags. When investigating traffic, compare
  function CPU, origin transfer and CDN requests separately. Count crawler
  traffic by actual function cost before considering any crawler restrictions;
  a large number of cached page hits is not evidence of heavy rendering.
- **camelCase everywhere.** Backend serializes via Pydantic alias
  generator; never type a snake_case field on the frontend.
- **Tailwind 4 + shadcn/ui.** Use `cn()` from `lib/utils.ts` for
  conditional classes. Card / Tabs / Table components are wrapped in
  `components/ui/`.
- **Emoji used sparingly** — the only intentional uses are the
  weather-condition badge (☀️ / ⛅ / 🌧️ + 💧 humidity) and the recap
  hero trophy. Date formatting goes through `date-fns`.

## Tests

Vitest, one file per testable module:

```sh
npm test
```

Image tests cover extension priority, remote fallbacks and lookups without
render-time filesystem calls. Playwright checks public pages against a
local API and database.

## Notes on Next 16

This codebase tracks the latest Next.js. Read the relevant guide in
`node_modules/next/dist/docs/` before introducing new patterns — App
Router conventions and caching semantics shift between minors.
