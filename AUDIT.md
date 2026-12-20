# Reliability review — 2026-12-21

## Rendering cost and data freshness

- Compared local production builds on the same isolated database. For 45
  requests (Le Mans, Monza, driver 135, 2026 standings and home in nine
  languages), the November production revision `649c1e2` used 2.08 s of
  Next process CPU on the first pass and 1.59 s on repeat. The new build
  used 1.24 s and 0.10 s, with 45 misses then 45 hits. The intermediate
  `6274f45` build used 1.61 s and 0.09 s in this run. These single-run
  samples measure local rendering, **not Vercel billing**.
- Kept full results and standings in the initial HTML, with compact row
  data across the client boundary. Verified 1,549 rows, headings and links
  against the previous build without JavaScript. English gzip HTML went
  from 157,793 to 31,210 bytes for Le Mans and 49,867 to 25,456 for Monza
  versus November. Deferred search and comparison charts. Changing
  language and season now requires no action POSTs.
- Checked all 6,246 sitemap URLs locally: HTTP 200, correct language,
  canonical and 62,460 alternate links, then 6,246 cache hits on repeat.
  Verified the 2018–19 season alias and simulated an empty new year in
  Chromium, Firefox and WebKit. Six image families passed size, repeat
  hit and invalid-ID checks.
- Verified 109 race summaries, 63 lap charts and 7,420 pit visits in 18
  logs. Simulated a lap and points correction: English and Korean results,
  standings and the affected driver updated while an unrelated race,
  archive, roster, rules and driver share image stayed cached. Race-week
  pages retained their 60-second window. Restored the isolated data.
- Checked 244,710 internal link occurrences for locale consistency and
  followed all 4,761 distinct linked paths outside the sitemap locally.
  All returned 200. Compared the displayed results of 436 sessions in nine
  languages (123,804 rows) to the API; Fuji qualifying showed its recorded
  cancellation. Checked 17,667 rows across all 450 standings tabs, including
  positions, points and profile links. These comparisons verify presentation
  against stored results, not independent adjudication of race sources.
- Reproduced incorrect predictions in seven languages: the simulator read
  translated race names as standard six-hour races. Score the original name,
  translate only the label and omit unused roster fields. In nine locales a
  shared prediction awarded 50 + 38 + 25 points for Le Mans, Bahrain and
  Lone Star to the driver and manufacturer. The 2026 English simulator
  shrank from 25,451 to 15,785 gzip bytes versus `1826b2c`.
- Passed 212 frontend tests, 241 backend tests and 108 Playwright scenarios
  (Chromium, Firefox, WebKit and mobile WebKit; no skips or retries).
  Repeated the frontend workflow on Linux Node 22 and the production build
  on Linux Node 24 locally. ESLint, type checks, Ruff, Bandit and the
  production npm dependency audit passed.

## Previous review — 2026-12-18

## Race rendering and cache review

- Compared local Next production builds against `df24c44` using the same
  isolated PostgreSQL snapshot and API. English gzip HTML fell from 158,016
  to 33,796 bytes for Le Mans, 49,631 to 27,179 for Monza, and 23,592 to
  14,871 for driver 135. The first render of those three pages plus
  2026 standings and the season home in all nine languages used 3.74 s
  versus 1.24 s of local Next process CPU (45 cache misses per build,
  followed by 45 hits). This single, race-heavy sample is **not** a
  measurement or projection of Vercel usage.
- Kept the classification in server HTML. Defer the two below-fold charts
  until near the viewport and fetch the pit log directly on expansion.
  Event summaries report availability without loading timing payloads.
  Compared all 109 races and 7,420 visits to the local database, including
  team IDs, classes, laps, order and durations. On a Korean mobile viewport,
  the 37 Le Mans pages and 38 filtered pages matched all 1,841 stops twice
  with one API request. All six share-card families returned 1200×630 PNGs,
  reused a cached image and rejected malformed identifiers.
- Exercised collector notifications locally. A corrected Monza lap and
  championship points refreshed both English and Korean results, standings
  and the driver profile. Unrelated archives and rules remained hits.
  Simulating race week brought event, live, standings, roster, driver and
  season home windows down to 60 s. An unchanged import queued no work.
  Restored test values; no production data was changed. The notification
  path requires configuration on both services and is not a TTL guarantee.
- Passed 204 frontend tests, 241 backend tests (including Linux Python 3.11)
  and 100 Playwright scenarios across Chromium, Firefox, desktop WebKit and
  mobile WebKit. Repeated the new race scenarios twice per project. Production
  build, type checks, ESLint, Ruff, Bandit and npm production audit passed.

## Previous review — 2026-12-01

## Public rendering and discovery

- Build the driver, car and circuit filename index before serving requests.
  The 2026 driver listing previously checked three missing files for each
  of 193 entries (579 checks on a render). Lookups now need no filesystem
  access, including misses; existing local overrides and remote fallbacks remain.
- Cache the completed-season summary once per season, shared across languages.
  The 2026 input included 307 race result rows from eight rounds. On the local
  production build, opening all nine languages for the 2013 archive reused
  one summary without rewriting it. Event, catalog and season tags invalidate it.
  The cold summary now reads the three championship tables once per season,
  not once per racing class; active race pages retain their own freshness policy.
- Use the routed championship year for cross-year seasons; identify the French
  24-hour race before translating and keep both editions in 2018–19. A multi-day
  finale does not trigger the recap before its last day; known live or cancelled
  results do not supply recap winners.
- Match the ending year of split-calendar championships in Wikipedia and both
  Al Kamel selectors. The single-year Wikipedia links for 2019 and 2020 were 404s.
  Keep the combined GT title separate from a race class or prototype title.
  A data migration only relabels entire snapshots matching the published
  positions, names and points in [2018–19](https://en.wikipedia.org/wiki/2018%E2%80%9319_FIA_World_Endurance_Championship),
  [2019–20](https://en.wikipedia.org/wiki/2019%E2%80%9320_FIA_World_Endurance_Championship)
  and [2021](https://en.wikipedia.org/wiki/2021_FIA_World_Endurance_Championship).
  On the read-only production copy this was 5 + 3 + 2 manufacturer rows;
  their IDs, places and points stay unchanged. Historic home pages now use
  LMP1 champions, not a Hypercar heading before the class existed.
- The [2014](https://en.wikipedia.org/wiki/2014_FIA_World_Endurance_Championship)
  and [2015](https://en.wikipedia.org/wiki/2015_FIA_World_Endurance_Championship)
  privateer drivers' standings had also been read as team standings. Match
  the full faulty snapshots before changing them. Preserve all eleven old
  rows in source revisions, retain the six true team results and their IDs,
  restore their car numbers and remove the five spurious team positions.
  Replaying the season standings parser on 13 archived source pages after
  the repairs passed the per-category coverage guard (rolled back locally).
- Read sitemap membership from a dedicated 5,841-byte API inventory on the
  local 14-season copy: one cold frontend API request instead of 33. The old
  and new XML contain identical sets of 6,246 URL blocks, including 62,460
  alternate links. The sitemap has its own URL-change notification and daily
  fallback, independent of live race data. Delivery only reads the oldest
  32 pending queue entries. A new public guest during a timing-only import
  also refreshes its season's roster.
- Changed the winner of a completed race on an isolated copy. All nine
  languages showed the amended winner; unrelated archive, rules and sitemap
  remained cache hits. A guest addition/removal changed 6,246 → 6,255 →
  6,246 sitemap URLs and updated the roster. Simulated race-week pages kept
  their 60-second cache while the sitemap retained its daily fallback. No
  test mutations were made to the production database.
- 228 backend tests passed on Linux Python 3.11 and local Python 3.14;
  200 frontend tests and 88 browser scenarios passed across Chromium, Firefox,
  desktop Safari and iPhone WebKit. The production build, type/lint checks,
  dependency scans and the PostgreSQL 17 migration/schema checks passed.
  The 14-season API sweep sent 110,098 local requests including the combined
  GTE filter. No unexpected 5xx; the only 503 was the intentionally offline
  collector-health fixture. These are not production traffic measurements.

## Previous review: cache and data publication

- Separate shared reference data from results that change around race week.
  A local production build returned daily caches for archive homes,
  standings, rosters, race/session pages and rules. Recent results retained
  the one-hour fallback; a simulated race week returned 60-second caches
  for the current home, race, standings and simulator. At the time the
  sitemap retained its one-hour regeneration window; see the update above.
- Stage event, season and catalog change markers with the data transaction
  and notify the frontend after commit. Unchanged poll timestamps and
  regenerated row IDs don't count as changes. The collector keeps pending
  scopes on delivery failure and has a bounded retry cadence. Existing
  time-based caches remain the fallback.
- Simulated a late result and points correction against local snapshots.
  Updated the affected race in two languages and the corresponding
  season standings while an unrelated race, season and rules page remained
  cache hits. An open race tab issued no page request on an unchanged
  check and refreshed once to show a changed lap.
- Driver, manufacturer and season comparisons and the championship
  simulator use shared, cacheable page shells. Selection, empty state,
  back/forward and query/hash sharing stay in the browser. Missing rows
  come directly from Railway, with bounded concurrency and retry. Driver
  comparison reads only the requested class, not career history. Lap
  charts also read Railway directly and support 304 responses.
- Fixed an anonymous HTML row at P17/31 in the 2026 Monza LMGT3
  driver standings. The [official final classification](https://files.alkamelcloud.com/wec/results/15_2026/08_AUTODROMO%20NAZIONALE%20DI%20MONZA/689_FIA%20WEC/ZZ_Final%20Championship%20Points/04_2026_FIA_Endurance_Trophy_for_LMGT3_Drivers_After_Monza.pdf)
  identifies Martin Berry; the race classification and completed-round
  roster identify #61. The narrowly matched repair records its evidence
  without changing race attendance or assigning unidentified points.
  Rebuilt the full 2026 season from source on isolated PostgreSQL:
  eight rounds, 112 driver, 18 team and eight manufacturer standings.
- Verification: 219 backend tests; 193 frontend tests; 84 browser
  scenarios across Chromium, Firefox, desktop and mobile WebKit.
  Production build, ESLint, TypeScript, Ruff, Bandit and PostgreSQL 17
  migrations/schema comparison passed. The local snapshot API sweep
  made 100,353 requests with no unexpected 5xx. These checks are not
  measurements of production CPU savings.

## Earlier public rendering review — 2026-11-21


- Read language and season from the URL, and generate reusable public HTML
  on demand. Root preference negotiation and compatibility redirects are
  kept separate from canonical page traffic. User-selected comparisons and
  simulator picks stay outside the shared page cache.
- Cache results by race and session. Historical session query links redirect
  to the right tab without splitting the race's search canonical. Keep the
  existing share-image endpoints and return real 404s for missing races.
- During race week, a visible race tab checks a compact Railway change
  token. An unchanged minute makes no page refresh request. Clocks update
  locally, and session transitions can refresh independently of timing
  publications. The collector's existing schedule is unchanged.
- Update Next.js and related dependencies to patched versions. Production
  npm and Python dependency scans report no known advisories.
- Local verification: 207 backend tests, 178 frontend tests, 64 browser
  scenarios across Chromium, Firefox, WebKit and mobile WebKit. Production
  build, lint/type checks and PostgreSQL 17 migration/schema checks passed.
  A read-only production copy served 20,429 API checks with no unexpected
  5xx. Cache checks confirmed separate language/season pages and private
  tool responses. A simulated race week confirmed the 60-second page
  cache and that an amended lap appeared in an already-open tab.

## Multilingual follow-up

- Review nine-language metadata, canonical/hreflang links, navigation,
  comparison controls and shared rule explanations. This pass does not
  claim independent verification of every historical race or local search volume.
- Localize champion badges and comparison removal labels in all nine languages.
  Continue to the explicit language URL when saving the preference fails,
  including an old tab whose Server Action is no longer available after deployment.
- Remove the inherited English/Korean keyword list from other languages.
  Localized titles, descriptions, canonical URLs and hreflang remain in place.
- Correct rules using FIA WEC 2026 Sporting Regulations v1.2, articles 6.2.2,
  10.2.1 and 13.3.3, and LMH Technical Regulations article 5.3.2: ten cars
  advance per class; LMGT3 requires Bronze plus another Bronze/Silver;
  front-axle deployment speed follows BoP; success handicap can affect mass
  and/or power. Retain the verified new-homologation ERS requirement (5.3).
- Remove unsupported shared tyre-compound and blanket 2032 validity claims,
  explain all three points tables, and link the current official regulations.
  Apply these corrections to all nine translations and generated FAQ text.
- Sources: https://www.fia.com/regulation/category/118 and
  https://www.fiawec.com/en/page/regulations-1; Goodyear supplier confirmation:
  https://www.fiawec.com/en/news/goodyear-extends-lmgt3-tyre-partnership-with-long-term-commitment/13610
- Local checks: 144 backend tests, 163 frontend tests, ESLint, TypeScript,
  production build and npm production dependency audit passed. Production
  DB and collection health endpoints returned healthy during the review.
  No collection frequency, database contents or infrastructure settings changed.


## Race integrity and browser follow-up

- Correct Le Mans full-distance scoring to 50/36/30/24/20/16/12/8/4/2;
  keep the separate 8–10 hour and 6 hour tables. Replace incorrect test
  expectations, simulator calculations and both language explanations.
  Published championship totals remain independent of these estimates.
- Match driver standing entries within the same class and select transfers
  by the latest scheduled round at that snapshot. Prefer the car's brand.
  Carry crew round eligibility to simulations and deduplicate awarded IDs.
- Calculate live duration from untranslated names, choose event dates in
  circuit time, and prefer completed/final or fresh live source state.
  Refresh visible race-detail/live pages once per minute during race week;
  suspend requests in hidden tabs and clean up on navigation. Existing
  source polling and server caches still determine end-to-end freshness.
- Reject duplicate classified positions, class mismatches and unidentified
  entries before publishing timing. Le Mans guest entries in tracked classes
  require explicit guest mode and source team/crew identity; log omitted
  non-season entries. Full guest-roster ingestion is not claimed here.
- Remove cancelled-event BoP dependencies transactionally and clear old
  posters when the circuit changes. Checkpoint write failures cannot mask a
  completed ingest, and schedule reload failure cannot abort all hot polls.
- Persist full/hot/recovery outcomes and last success in a reserved health
  checkpoint namespace. `/health/ingest` returns non-cached 503 on failed,
  missing or stale collection; race-week/hot thresholds are stricter.
  It is separate from Railway's process liveness check to avoid API restart
  loops. This adds a diagnostic endpoint, not an external alert subscription.
- Browser verification exposed stale season-selector props after navigation;
  use the canonical URL and verify switching in both directions.
- Local source reconciliation: 2026 full ingest succeeded on isolated
  PostgreSQL, with 8 events, 35 season cars, 110 driver standings and 176
  race rows. COTA's 35 rows match official position (unclassified normalized
  to zero), laps, best lap and status. Le Mans class winners return 50 points.
- Local API sweep: 19,213 requests across 14 seasons; no unexpected failures.
  The offline ingestion-health endpoint intentionally returns degraded 503.
  This is regression/integration evidence, not proof of all historical facts
  or a production load benchmark.
- Final checks: 144 backend tests, 121 frontend tests, Ruff, Bandit, ESLint,
  TypeScript, production build, npm production dependency audit and PostgreSQL
  schema comparison passed. All 44 browser scenarios passed across Chromium,
  Firefox, WebKit and mobile WebKit (the final mobile scenario was rerun
  after overlapping test runners collided while cleaning trace artifacts).
  The season-switch regression also passed five consecutive Chromium runs.
  GitHub-hosted jobs remain blocked by the account billing lock; local runs
  are not represented as successful GitHub Actions checks.

## Post-race collection follow-up

- Scope: championship driver identity, off-week source checkpoints, and the
  scheduler's live/post-race failure paths. This is a focused follow-up, not
  a new claim of line-by-line verification of the entire repository.
- Resolve substitute drivers across car numbers only by a unique normalized
  full name in the same season and class. Keep roster coverage validation,
  duplicate-row rejection and the car-scoped alias fallback.
- After a full-season failure, independently reconcile up to two races from
  the past 14 days outside their live windows. Include already-final files
  so late corrections remain eligible; wrap helper commits in an outer
  transaction to avoid publishing partial recovery.
- Missing checkpoint storage falls back to normal ingestion. Future-dated
  checkpoints cannot suppress a rebuild.
- Backend: 134 tests passed. Frontend: 115 tests passed, plus ESLint and
  TypeScript checks. These checks do not measure production throughput.

## Expanded verification and refactoring

- Backend: 113 tests passed on local Python 3.14 and production-compatible
  Python 3.11. Ruff correctness checks (`F,E9`) and Bandit passed.
- Frontend: 115 tests passed; ESLint, TypeScript, production build and npm
  audit passed. GitHub verification now runs on pull requests and main pushes.
- Isolated API sweep: 19,212 requests across every documented GET route,
  existing identifiers, all 14 seasons, classes and invalid parameters:
  16,917 HTTP 200, 1,850 HTTP 422, 120 HTTP 404, 325 HTTP 400; zero 5xx.
  These are local snapshot checks, not production latency measurements.
- Browser checks: 40 navigation scenarios plus four expanded accessibility
  scenarios across Chromium, Firefox, WebKit and
  iPhone-sized WebKit. All page families in both languages; entity details;
  search success/failure; language/season navigation; compare removal;
  simulator input/reset; race session tabs and class filters; historical
  2012/2018/2023/2025 pages; legacy redirects and invalid identifiers.
  Homepage plus six data/tool page accessibility checks found no
  serious/critical WCAG violations after fixing simulator selector semantics
  and regulation definition-list markup and keyboard access to scroll tables;
  desktop/mobile screenshots were also inspected.
- GitHub-hosted verification could not start: the account reports a billing
  lock. No billing/security settings were changed. The corresponding checks
  were run locally; this is not recorded as a successful GitHub Actions run.
- PostgreSQL 17: full migration chain and schema comparison passed. Full
  2026 source reconciliation passed after the final collector changes;
  archive reconciliation was separately exercised against the local copy.

### Changes in this pass

- Shared latest-standing snapshot selection respects round chronology and
  separate class calendars. Career/title reads no longer count intermediate
  standings as extra titles. Fourteen-season career tests use at most five
  SQL statements per driver/team/manufacturer profile.
- Batch career queries and remove duplicate historical lookup logic; keep
  race history across a driver's car changes and prefer the vehicle's brand.
- Import actual official race lineups, resolve known same-car name aliases,
  preserve unmatched substitute names and record lineup corrections.
- Match circuit assets to the actual event, not a country-wide first match;
  reuse schedule slug discovery. Missing/empty/duplicate calendar inputs fail
  before replacing valid data. Local mock/experimental standings writers
  require explicit local-only confirmation.
- Preserve BoP references when merging duplicate car models, reject conflicting
  published adjustments, and resolve curated BoP by exact season and round.
- Disable speculative table-link rendering; memoize identical timeout-bounded
  API reads per server render while retaining adaptive persistent caching.
- Preserve language/season in search and comparisons, including deliberately
  empty selections. Reject duplicate/obsolete simulator picks. Use published
  positions to resolve equal-point leaders and fix fractional lap-time sorting.
- Fix Safari timestamp hydration, detail-page headings, accessible search
  controls, retired Korean BoP links and preview CORS scope. Stop inferring
  clouds from humidity or sitemap modification dates from race/year dates.

### Coverage interpretation

The automated sweeps enumerate API identifiers and browser page families;
they are not a line-by-line proof or independent verification of every
historical sporting fact. Unit-suite backend statement coverage alone was
55% before the final regression additions; integration/source/browser checks
are separate. Existing source-authority constraints below still apply.

## Verification performed

- Backend test suite: 92 passing tests, including result-state, attendance,
  source ownership, transaction rollback, migration and cache regressions.
- Frontend: 104 passing tests; lint, TypeScript and production build passed.
- Read-only production snapshot: 14 seasons, 109 events, 434 sessions and
  12,912 result rows. Exercised 3,336 GET requests across documented API route
  families and existing entity IDs on an isolated copy; no 5xx responses.
- PostgreSQL 17: complete migration chain from an empty database; latest
  migration downgrade/re-upgrade; model/schema comparison passed.
- Dependency checks: npm audit and local Python environment audit passed.
- Full 2026 ingestion against current upstream sources completed on the
  isolated database after correcting the local-date cutoff.
- Follow-up: full 2026 ingestion and 2025 archive reconciliation passed on
  isolated production copies. Latest PostgreSQL migration round trip and
  schema comparison passed. Production data was not used for load testing.

## Changes

- Record race snapshot status, source URL and collection timestamp. Separate
  a full-duration classification (`completed`) from an explicitly final file.
- Exclude known live snapshots from career totals and winner histories.
  Legacy rows without provenance retain the conservative past-date fallback.
- Apply actual driver lineups/round participation to driver profiles.
- Resolve manufacturer entries from the vehicle model, falling back to team.
- Preserve car IDs and images during season rebuilds; reject reduced timing
  coverage for review instead of silently discarding existing results.
- Cache source documents within one collection only, never between polls.
- Keep latest available classification when newer weather files appear first.
- Continue independent live collection when full-season validation fails.
- Fix invalid countdown values, hydration mismatch, continued request fan-out
  after errors, unknown-season circuit fallback and image-path traversal.

## Limitations and follow-up

### Post-race corrections

- Final publication does not mean immutable: completed/final snapshots can
  change positions, laps and status. Published championship points may decrease
  or become negative. Regression tests cover penalties and reinstatement.
- Store changed completed race classifications and championship tables in
  `source_revisions`, transactionally with the applied data. Identical payloads
  are deduplicated; history begins at deployment, not retroactively.
- DSQ/excluded/non-classified/DNS entries no longer receive estimated points,
  wins or podiums. Unclassified results are not interpreted as a P0 finish.
- Current-season full collection remains hourly in race week and six-hourly
  otherwise; active-session timing remains five-minute polling. At 03:00 UTC
  outside race week, reconcile one historical season's standings and race
  timing. January-April prioritize the previous season; otherwise rotate the
  archives by date. Failures roll back and are logged, not silently accepted.
- Keep recent race/season caches hourly for 120 days beyond the race-week
  window; older archives retain daily caches. These are revalidation windows,
  not guaranteed publication-to-screen latency.
- Race detail displays collected state, source and UTC collection timestamp.
  Estimated charts and per-race points are labelled separately from published
  championship totals. Progression uses at most two data queries, plus route
  season/class lookup, and actual participating driver lineups.
- Targeted practice refresh updates existing rows in place and validates
  coverage before applying changes. Seasonal full refresh remains atomic.

### Remaining constraints

- Request coverage is not proof of semantic correctness for every historical
  value or every browser interaction. Tests do not exhaust all inputs.
- A local-time completion cutoff incorrectly expected round-five entrant
  Ricky Taylor in pre-race standings. Completion now uses the shared UTC/
  collected-state rule. Source roster validation remains enabled.
- Legacy result finality is unknown until recollected; reduced/shortened races
  require explicit final publication. Hour-based completion is not FIA signoff.
- Championship progression and per-race displayed points remain explicitly
  labelled estimates, not a replacement for official tables. Manufacturer
  charts sum entry estimates; they do not implement championship eligibility.
- Corrections only published in stewards' PDFs/notices, but not reflected in
  the collected timing/table sources, are not automatically interpreted.
  A missing entrant is not assumed disqualified: reduced source coverage is
  rejected for review. Archive standings rely on secondary Wikipedia tables.
  Archive rotation is best-effort and pauses in race week; no all-years SLA.
- Car identity is stable, but result/standing rows are still season-rebuilt in
  an atomic transaction. Fully incremental ingestion remains future work.
- Historical migration scripts target PostgreSQL, not SQLite ALTER constraints.
