# WEC Dashboard

An unofficial fan dashboard for the FIA World Endurance Championship.
Schedule, lap-by-lap race results, sector breakdowns, V-max, weather,
session-by-session standings progressions, circuit layouts, and a
recap home for past seasons going back to 2012 (HYPERCAR / LMP1 /
LMP2 / LMGTE Pro / LMGTE Am).

**Live**: [wecdash.com](https://www.wecdash.com)

## What's in here

- **Live race weekend** — next-race countdown and adaptive five-minute Al
  Kamel collection. Visible race tabs check Railway directly for changes
  during race week; unchanged data does not trigger a page refresh.
- **Race detail page** — qualifying sector breakdown on the pole
  card, V-max column on the race classification, Al Kamel position
  chart, pit-stop log, weather emoji badge per session tab.
- **Past-season recap home** — Champions card per class (drivers /
  team / manufacturer), Le Mans spotlight, every-round-at-a-glance
  grid, mini progression charts. Adapts to whatever class taxonomy
  the season ran (LMP1+LMP2+LMGTE PRO+LMGTE AM in 2014-2020,
  HYPERCAR+LMGT3 since 2024).
- **Circuit pages** — per-track SVG layouts (CC-BY-SA from Wikimedia
  Commons), country-keyed, served straight from `public/circuits/`.
- **Rules / BoP** — 2026 regulations summary, success-handicap
  explainer, points tables.
- **Nine languages** — English, Korean, Japanese, Simplified Chinese,
  French, German, Italian, Spanish and Brazilian Portuguese. The header
  menu saves the visitor's choice. The bare home URL uses that preference,
  then Vercel's country code, then weighted browser languages. Explicit
  language URLs always win. No external geolocation requests or IP storage.
  Catalogs and SEO copy live in `frontend/messages/` and `frontend/src/i18n/`.
- **Fuji 2026 guide** — collected session timetable with explicit UTC+9
  labels, official viewing links and current championship context.
- **Mobile / tablet / desktop** — responsive end-to-end (320 px → 4K).
  Mobile-first Tailwind v4 breakpoints, header logo / hero / table /
  card grids tuned per viewport.
- **Past-season car photography** — when fiawec.com publishes a new
  season the previous season's car images vanish. The backfill module
  walks the Internet Archive (Wayback Machine) per car number across
  multiple probe dates and rescues the original press shots from
  `/ecm-prod/` (2018+) and `/ecm/` (2016-2017). Covers 2017 and
  2022-2025 today. See `backend/app/ingest/fiawec_assets.py`.
- **SEO** — full sitemap of every static + dynamic route (events,
  drivers, teams, cars, circuits) across all seasons, robots.txt,
  localized page descriptions, OG / Twitter metadata, self-canonical
  URLs and reciprocal nine-language hreflang links (English x-default).

## Architecture

```
         ┌──────────────────┐         ┌─────────────────────┐
         │  frontend (Next) │ ──API──▶│  backend (FastAPI)  │
         │ Vercel page cache│         │  Railway + Postgres │
         └──────────────────┘         └─────────────────────┘
                                              ▲
                                              │ scheduled ingest
                                              │
                                       ┌──────┴───────┐
                                       │  Wikipedia   │
                                       │  Al Kamel    │
                                       │  fiawec.com  │
                                       └──────────────┘
```

- **`frontend/`** — Next.js 16 (App Router), Tailwind v4, shadcn/ui,
  Recharts, next-intl (nine locales). Off-week production builds with collector
  notifications pre-render seasonal archives, tools, profiles, race pages and
  shared social images. One image serves all translations of an entity.
  The inventory is capped in `frontend/src/lib/prerender.ts`; overflow, previews,
  race weeks and missing calendars use on-demand generation with the same
  cache tags and freshness rules. Language and season come from the URL; only
  entry points and compatibility redirects need Proxy. Comparison and
  simulator pages cache a common page per locale and season; only the
  browser reads the shared-link selections. New comparison rows, lap
  charts near the viewport and expanded pit logs come directly from
  Railway. Pit visits are filtered by class before paging in sets of 50.
  Race-week results, standings and profiles use a 60 s revalidation window.
  With collector notifications, recent results/standings fall back to six
  hours during the 120-day appeal window; profiles can be reused for up to
  28 days, shortening before race week. Without a server secret, recent
  results/standings and profiles fall back to one and six hours respectively.
  Distant rounds use at most a day; older race archives use a week. Standings
  changes expire careers for the participating years. Profile share images
  refresh on catalog changes, not on points-only updates. The sitemap
  retains a separate daily fallback.
  These are demand-driven cache windows, not polling or collection intervals.
- **`backend/`** — FastAPI 0.115, SQLAlchemy 2, Alembic, Postgres on
  Railway. Ingestion modules pull race data from Wikipedia, Al Kamel
  CSVs, fiawec.com, and the Internet Archive (for past-season images).

## Quick start

You need **Python 3.11+**, **Node 20+**, and a Postgres database
(local or hosted). Two terminal tabs — one for backend, one for
frontend.

```sh
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
echo "DATABASE_URL=postgresql+psycopg://user:pw@localhost:5432/wec" > .env
echo "ENVIRONMENT=dev" >> .env
alembic upgrade head
python -m app.seed                # local mock data
python -m app.curate_car_models   # apply curated car specs
uvicorn app.main:app --reload     # http://localhost:8000

# Frontend (new terminal)
cd frontend
npm install
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm run dev                       # http://localhost:3000
```

See [`frontend/README.md`](frontend/README.md) and
[`backend/README.md`](backend/README.md) for deeper setup, ingest CLI,
and curation flow.

## Project structure

```
wec-dashboard/
├── backend/
│   ├── alembic/versions/        # Schema migrations
│   ├── app/
│   │   ├── data/                # Curated specs (car_specs.py, bop.py)
│   │   ├── ingest/              # Wikipedia + Al Kamel + fiawec scrapers
│   │   ├── models/              # SQLAlchemy ORM
│   │   ├── routers/             # FastAPI routes (one file per resource)
│   │   ├── curate_car_models.py # Apply data/car_specs.py to DB
│   │   ├── curate_bop.py        # Apply data/bop.py to DB
│   │   ├── seed.py              # Reset DB to mock data (dev only)
│   │   ├── schemas.py           # Pydantic response schemas (camelCase)
│   │   └── main.py              # FastAPI app
│   ├── railway.toml             # Deploy config (alembic + curators)
│   └── requirements.txt
└── frontend/
    ├── messages/                # Nine next-intl translation catalogs
    ├── public/
    │   ├── cars/                # Car-model PNGs/WebPs (slug-keyed)
    │   ├── circuits/            # Track layout SVGs (ISO-3-keyed)
    │   └── drivers/             # Optional driver-photo overrides
    ├── src/
    │   ├── app/[locale]/        # Public language, season and detail pages
    │   ├── app/sitemap.ts       # Dynamic sitemap (all seasons, all routes)
    │   ├── app/robots.ts        # robots.txt
    │   ├── components/          # Shared UI + cards
    │   ├── i18n/                # next-intl config and landing negotiation
    │   └── lib/
    │       ├── api.ts           # Typed API client
    │       ├── car-image.ts     # Local car render from the build-time index
    │       ├── circuit-image.ts # Track map selection
    │       ├── driver-image.ts  # Local portrait override
    │       ├── locale-names.ts  # EN/KO names for circuits & events
    │       └── season.ts        # Season route validation
    └── vitest.config.ts
```

## Deployment

- **Frontend**: every push to `main` deploys to Vercel.
- **Backend**: every push triggers Railway. The `preDeployCommand` in
  `railway.toml` runs `alembic upgrade head && curate_car_models &&
  curate_bop` so schema and curated data are always in sync with the
  committed code.
- **Ingest cron**: a separate Railway service runs `python -m
  app.ingest.wikipedia` hourly. The process skips most full off-week pulls,
  keeps hourly race-week metadata/standings refreshes, and polls only the
  active event's Al Kamel timing files every five minutes around sessions.
  Outside race week, six-hour checks revalidate the source pages and timing
  files used by the last successful rebuild. ETag/Last-Modified validators
  avoid unchanged downloads where supported; otherwise content hashes detect
  in-place corrections. Identical inputs skip parsing and season replacement.
  A full rebuild is still required at least every 24 hours, after any failed
  source read, or when no successful checkpoint exists. Race-week/live pulls
  and daily archive checks do not use this skip gate. Explicit one-shot CLI
  ingestion also bypasses it for repairs.
- **Cache refresh**: set a shared random `CACHE_REVALIDATION_SECRET` (at
  least 32 characters) in
  Vercel Production and `wec-cron`, and set
  `CACHE_REVALIDATION_URL=https://www.wecdash.com/api/revalidate` on the
  cron. The collector queues changed event/season scopes and changes to
  the sitemap's URL inventory in the data transaction. It notifies
  Vercel after commit and retries failures on later runs. Configure both
  services together: the frontend selects longer off-week windows based
  on its secret alone. Verify delivery after deployment. If notifications
  are disabled, remove the frontend secret to restore shorter fallbacks.

## License

[MIT](LICENSE) — fan project, not affiliated with FIA / ACO / WEC.
Press images are editorial-use only with manufacturer credit; see
`backend/app/data/car_image_sources.md`.
