"""Ingest WEC season data from Wikipedia.

Sections covered: calendar (events), entry list (teams/cars/drivers),
race-results summary (winners only), and standings (drivers, teams,
manufacturers — whichever championships exist for that class).

Run:
    .venv/bin/python -m app.ingest.wikipedia
"""
import re
import sys
from datetime import date, datetime, timezone
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup, Tag

from app.circuit_tz import tz_for_circuit
from sqlalchemy import delete, select, func
from sqlalchemy.orm import Session

from app import models
from app.db import SessionLocal, engine
from app.ingest.snapshot import source_snapshot
from app.ingest.change_detection import fetch_text
from app.race_state import completed_race_filter
from app.ingest._common import (
    get_or_create_race_class,
    get_or_create_season,
    upsert_car_model,
    upsert_driver,
    upsert_manufacturer,
    upsert_team,
)

USER_AGENT = "wec-dashboard/0.1 (https://github.com/maysun0907/wec-dashboard)"


class SourceDataError(RuntimeError):
    """The upstream page was readable but its data cannot be safely ingested.

    This is deliberately distinct from a database or application failure: the
    scheduled collector can retain the last known-good data and report the
    rejected source without being marked as a crashed deployment.
    """


# WEC race numbers are numeric strings so leading zeroes (for example Aston
# Martin #007) remain intact.  The database column is varchar(10), but a
# stricter source check catches a shifted Wikipedia table before it reaches a
# write operation.
_CAR_NUMBER_RE = re.compile(r"^\d{1,10}$")


def url_for_year(year: int) -> str:
    # Our archive keys use the championship's ending year.
    edition = {2019: "2018–19", 2020: "2019–20"}.get(year, str(year))
    return f"https://en.wikipedia.org/wiki/{edition}_FIA_World_Endurance_Championship"


def current_utc_year(now: datetime | None = None) -> int:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).year


DEFAULT_YEAR = current_utc_year()
DEFAULT_URL = url_for_year(DEFAULT_YEAR)

MONTHS = {
    "January": 1, "February": 2, "March": 3, "April": 4, "May": 5, "June": 6,
    "July": 7, "August": 8, "September": 9, "October": 10, "November": 11,
    "December": 12,
}

# Minimal mapping for circuits we care about; expand as needed.
COUNTRY_CODES = {
    "Italy": "ITA", "France": "FRA", "Belgium": "BEL", "Brazil": "BRA",
    "United States": "USA", "Japan": "JPN", "Bahrain": "BHR", "Qatar": "QAT",
    "Spain": "ESP", "United Kingdom": "GBR", "Germany": "DEU",
    "Portugal": "PRT", "China": "CHN",
}

# Circuit length + country fallback by exact name match. Wikipedia's calendar
# table doesn't carry length and the location cell sometimes has no comma to
# parse a country code out of, so we hard-code 2026 circuits to keep the UI
# from showing "UNK · 0.000 km" rows.
CIRCUIT_INFO: dict[str, tuple[str, float]] = {
    "Imola Circuit": ("ITA", 4.909),
    "Circuit de Spa-Francorchamps": ("BEL", 7.004),
    "Circuit de la Sarthe": ("FRA", 13.626),
    "Interlagos Circuit": ("BRA", 4.309),
    "Circuit of the Americas": ("USA", 5.513),
    "Fuji Speedway": ("JPN", 4.563),
    "Losail International Circuit": ("QAT", 5.419),
    "Bahrain International Circuit": ("BHR", 5.412),
    # Published 2026 WEC race pages: /en/race/6-hours-of-{venue}-2026.
    "Circuit de Barcelona-Catalunya": ("ESP", 4.657),
    "Monza Circuit": ("ITA", 5.793),
}

# Wikipedia article title per manufacturer. We resolve the article first to
# get its `wikibase_item` (Wikidata QID) — searching Wikidata directly often
# matches the wrong entity (e.g., 'Ferrari' → Enzo Ferrari instead of the
# company). For motorsport-tied names, prefer the racing-arm article.
MANUFACTURER_WP_TITLE: dict[str, str] = {
    "Alpine": "Alpine_(automobile)",
    "Genesis": "Genesis_Motor",
    "McLaren": "McLaren_Racing",
    "Aston Martin": "Aston_Martin",
    "Mercedes-AMG": "Mercedes-AMG",
    "Ford": "Ford_Motor_Company",
}

# Hand-picked overrides. Wikidata's P154 often returns wordmark logos for
# big brands; a motorsport dashboard reads better with iconic badges. URLs
# below have been verified to return 200.
MANUFACTURER_LOGO_OVERRIDE: dict[str, str] = {
    "Toyota": "https://upload.wikimedia.org/wikipedia/commons/9/9d/Toyota_carlogo.svg",
    "Genesis": "https://upload.wikimedia.org/wikipedia/en/8/83/Genesis_division_emblem.svg",
    # Wordmark → iconic badge:
    "Ferrari": "https://upload.wikimedia.org/wikipedia/en/3/36/Prancing_horse.svg",
    "Peugeot": "https://upload.wikimedia.org/wikipedia/en/9/9d/Peugeot_2021_Logo.svg",
    "Cadillac": "https://upload.wikimedia.org/wikipedia/en/6/66/Cadillac_logo_BW.svg",
    "BMW": "https://commons.wikimedia.org/wiki/Special:FilePath/BMW.svg",
    "Porsche": "https://upload.wikimedia.org/wikipedia/en/c/c2/Porsche_Logo_2024.png",
    "Aston Martin": "https://upload.wikimedia.org/wikipedia/en/8/8f/Aston_Martin_Lagonda_brand_logo.svg",
}


# ---------------------------------------------------------------------------
# HTML fetch + table parsing
# ---------------------------------------------------------------------------


def fetch_html(url: str) -> str:
    from app.ingest.snapshot import documents
    cache = documents.get()
    if cache is not None and url in cache:
        return cache[url]
    body = fetch_text(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=30.0,
    )
    if cache is not None:
        cache[url] = body
    return body


def fetch_manufacturer_logo(name: str) -> str | None:
    """Resolve a manufacturer's logo via Wikipedia → Wikidata P154.

    Steps:
    1. Manual override (curated URLs for cases Wikidata gets wrong).
    2. Hit Wikipedia summary on a known article title to read `wikibase_item`
       (the Wikidata QID); this avoids search ambiguity.
    3. Fetch the P154 (logo image) claim from Wikidata.
    4. Build a Special:FilePath URL on Wikimedia Commons.
    """
    if name in MANUFACTURER_LOGO_OVERRIDE:
        return MANUFACTURER_LOGO_OVERRIDE[name]
    title = MANUFACTURER_WP_TITLE.get(name, name.replace(" ", "_"))
    headers = {"User-Agent": USER_AGENT}

    try:
        summary = httpx.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}",
            headers=headers,
            timeout=10.0,
        )
        if summary.status_code != 200:
            return None
        qid = summary.json().get("wikibase_item")
        if not qid:
            return None
    except (httpx.HTTPError, KeyError):
        return None

    try:
        claims = httpx.get(
            "https://www.wikidata.org/w/api.php",
            params={
                "action": "wbgetclaims",
                "entity": qid,
                "property": "P154",
                "format": "json",
            },
            headers=headers,
            timeout=10.0,
        )
        if claims.status_code != 200:
            return None
        rows = claims.json().get("claims", {}).get("P154", [])
        if not rows:
            return None
        filename = rows[0]["mainsnak"]["datavalue"]["value"]
    except (httpx.HTTPError, KeyError):
        return None

    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{filename.replace(' ', '_')}"


def fetch_driver_photo(title: str) -> str | None:
    """Pull the lead-image thumbnail for a driver's Wikipedia article.

    `title` should be the article title (e.g., 'Sébastien_Buemi'), typically
    extracted from the entry-list anchor href. The summary REST endpoint
    returns disambiguation pages with type=='disambiguation' — those have no
    portrait; skip them. Returns the thumbnail.source URL (~320px wide) or
    None if the article has no lead image.
    """
    headers = {"User-Agent": USER_AGENT}
    try:
        r = httpx.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}",
            headers=headers,
            timeout=10.0,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        if data.get("type") == "disambiguation":
            return None
        thumb = data.get("thumbnail") or {}
        src = thumb.get("source")
        return src if isinstance(src, str) else None
    except (httpx.HTTPError, ValueError):
        return None


def parse_driver_links(table: Tag) -> dict[str, str]:
    """Build a {anchor_text: wikipedia_title} map from any wikitable.

    The entry-list table links each driver to their article. We harvest
    every blue (non-redlink) anchor — overlapping with team/car names is
    harmless because consumers only look up by driver name.
    """
    out: dict[str, str] = {}
    for a in table.find_all("a", href=True):
        href = a["href"]
        href = href.removeprefix("https://en.wikipedia.org")
        if "redlink=1" in href or "action=edit" in href:
            continue
        if not href.startswith("/wiki/"):
            continue
        title = unquote(href.removeprefix("/wiki/").split("#")[0])
        name = _clean(a.get_text(" ", strip=True))
        if name and title:
            out.setdefault(name, title)
    return out


# Match Wikipedia footnote markers: [1], [12], [ a ], [b], [N 1], [Note 2], etc.
_REF_RE = re.compile(r"\s*\[\s*[^\[\]]{1,12}\s*\]\s*")


def _clean(text: str) -> str:
    """Strip Wikipedia footnote markers and normalize whitespace."""
    text = _REF_RE.sub("", text)
    return text.replace("\xa0", " ").strip()


def expand_rowspan(table: Tag, text_sep: str = " ") -> list[list[str]]:
    """Resolve rowspan/colspan into a uniform 2D grid of cell text.

    `text_sep` controls how text nodes within a single cell are joined.
    Use ``"\n"`` to preserve `<br>`/list-style separation (e.g., a Drivers
    column listing three names on three lines)."""
    rows_out: list[list[str]] = []
    pending: dict[int, tuple[str, int]] = {}  # col_idx -> (value, remaining)
    for tr in table.find_all("tr"):
        # Ignore rows owned by a nested presentation table.
        if tr.find_parent("table") is not table:
            continue
        out_row: list[str] = []
        col = 0
        # MediaWiki sometimes emits a formatting-only ``<tr
        # class="mw-empty-elt">`` between real rows.  It occupies no visual
        # table row, so consuming rowspans for it shifts every following
        # column.  Only direct cells belong to this row; nested table cells
        # must not affect the parent grid either.
        cells = list(tr.find_all(["th", "td"], recursive=False))
        if not cells:
            continue
        ci = 0
        while ci < len(cells) or col in pending:
            if col in pending:
                value, remaining = pending[col]
                out_row.append(value)
                if remaining > 1:
                    pending[col] = (value, remaining - 1)
                else:
                    del pending[col]
                col += 1
                continue
            td = cells[ci]
            ci += 1
            value = _clean(td.get_text(text_sep, strip=True))
            rs = int(td.get("rowspan") or 1)
            cs = int(td.get("colspan") or 1)
            for _ in range(cs):
                out_row.append(value)
                if rs > 1:
                    pending[col] = (value, rs - 1)
                col += 1
        rows_out.append(out_row)
    return rows_out


def find_table_by_heading(
    soup: BeautifulSoup, heading_pattern: str
) -> Tag | None:
    """Return the first wikitable preceded by a heading whose text matches `heading_pattern`
    (case-insensitive substring). Useful for locating section-specific tables."""
    pat = heading_pattern.lower()
    for table in soup.select("table.wikitable"):
        h = table.find_previous(["h2", "h3", "h4"])
        if h is not None and pat in h.get_text(" ", strip=True).lower():
            return table
    return None


def find_all_tables_by_heading(
    soup: BeautifulSoup, heading_pattern: str
) -> list[Tag]:
    """Return *all* wikitables whose nearest preceding heading matches."""
    pat = heading_pattern.lower()
    out: list[Tag] = []
    for table in soup.select("table.wikitable"):
        h = table.find_previous(["h2", "h3", "h4"])
        if h is not None and pat in h.get_text(" ", strip=True).lower():
            out.append(table)
    return out


def find_entry_tables(soup: BeautifulSoup) -> list[tuple[str, Tag]]:
    """Return [(canonical_class, table), ...] for every entry-list table on
    the season page. Class is derived from the table's nearest preceding
    H2/H3/H4 heading text, then run through _normalize_class so
    'LMGTE Pro' becomes 'LMGTE_PRO' etc. Tables whose heading we can't
    map to a class are skipped — that drops e.g. the standings tables
    which also have Entrant + Drivers in some seasons."""
    out: list[tuple[str, Tag]] = []
    # Track (class, heading-id) so LMP1-H + LMP1-L both contribute (they map
    # to LMP1 but live under separate headings) while a single class' entry
    # table doesn't get scraped twice from a constructor/sub-section table.
    seen_headings: set[tuple[str, int]] = set()
    for table in soup.select("table.wikitable"):
        first_tr = table.find("tr")
        if first_tr is None:
            continue
        headers = [
            _clean(h.get_text(" ", strip=True)) for h in first_tr.find_all(["th", "td"])
        ]
        if "Drivers" not in headers:
            continue
        # Older season pages use 'Entrant/Team' as a single combined column.
        if "Entrant" not in headers and "Entrant/Team" not in headers:
            continue
        h = table.find_previous(["h2", "h3", "h4"])
        if h is None:
            continue
        cls = _normalize_class(h.get_text(" ", strip=True))
        if cls is None:
            continue
        key = (cls, id(h))
        if key in seen_headings:
            continue
        seen_headings.add(key)
        out.append((cls, table))
    return out


# ---------------------------------------------------------------------------
# Schedule + practice + qualifying parsing (race-page level)
# ---------------------------------------------------------------------------


# Map raw schedule event labels onto our 5-bucket session type.
def _session_type_for(event_text: str) -> str | None:
    e = event_text.lower().strip()
    if e.startswith("free practice 1") or e == "practice 1":
        return "FP1"
    if e.startswith("free practice 2") or e == "practice 2":
        return "FP2"
    if e.startswith("free practice 3") or e == "practice 3":
        return "FP3"
    if e.startswith("free practice 4") or e == "practice 4":
        return "FP4"
    if e.startswith("warm up") or e.startswith("warm-up"):
        return "WARMUP"
    if e.startswith("final practice"):
        return "FP3"
    if e.startswith("qualifying") or e.startswith("hyperpole"):
        return "Q"
    if e.startswith("race"):
        return "RACE"
    return None


_SCHED_DATE_RE = re.compile(r"(?:\w+,\s+)?(\d{1,2})\s+(\w+)")
_SCHED_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_session_schedule(
    soup: BeautifulSoup, year: int, circuit_tz: str
) -> list[tuple[str, datetime]]:
    """Walk the 'Schedule' table on a race page and return one row per
    canonical session type (FP1/FP2/FP3/Q/RACE) with the earliest start
    time across any sub-sessions of that bucket — Hyperpole + class
    qualifyings collapse into Q. Returned datetimes are naive UTC."""
    h = next(
        (
            x
            for x in soup.find_all(["h2", "h3"])
            if x.get_text(" ", strip=True).lower() == "schedule"
        ),
        None,
    )
    if h is None:
        return []
    table = h.find_next("table")
    if table is None or not isinstance(table, Tag):
        return []
    rows = expand_rowspan(table)
    if len(rows) < 2:
        return []
    header = [_clean(c) for c in rows[0]]
    lower = {h.lower(): i for i, h in enumerate(header)}
    date_idx = lower.get("date")
    event_idx = lower.get("event")
    time_idx = next(
        (lower[k] for k in lower if k.startswith("time")), None
    )
    if date_idx is None or event_idx is None or time_idx is None:
        return []

    earliest: dict[str, datetime] = {}
    try:
        tz = ZoneInfo(circuit_tz)
    except Exception:
        tz = ZoneInfo("UTC")
    for row in rows[1:]:
        if len(row) <= max(date_idx, event_idx, time_idx):
            continue
        date_text = _clean(row[date_idx])
        time_text = _clean(row[time_idx])
        event_text = _clean(row[event_idx])
        kind = _session_type_for(event_text)
        if kind is None:
            continue
        m_d = _SCHED_DATE_RE.search(date_text)
        m_t = _SCHED_TIME_RE.match(time_text)
        if m_d is None or m_t is None:
            continue
        day = int(m_d.group(1))
        month_name = m_d.group(2)
        if month_name not in MONTHS:
            continue
        month = MONTHS[month_name]
        hour = int(m_t.group(1))
        minute = int(m_t.group(2))
        try:
            local = datetime(year, month, day, hour, minute, tzinfo=tz)
        except ValueError:
            continue
        utc = local.astimezone(timezone.utc).replace(tzinfo=None)
        if kind not in earliest or utc < earliest[kind]:
            earliest[kind] = utc
    return sorted(earliest.items(), key=lambda kv: kv[1])


def _practice_table_for(soup: BeautifulSoup, label: str) -> Tag | None:
    """Find the wikitable directly following a heading whose text equals
    the given practice label (e.g. 'Practice 1', 'Final practice')."""
    target = label.lower().strip()
    for h in soup.find_all(["h3", "h4"]):
        if h.get_text(" ", strip=True).lower() == target:
            t = h.find_next("table")
            if isinstance(t, Tag):
                return t
    return None


def parse_practice_fastest(
    table: Tag,
) -> list[dict]:
    """Practice tables list only the fastest car per class (Hypercar +
    LMGT3, sometimes LMP2). Returns one row per class with car number,
    driver, and lap time."""
    rows = expand_rowspan(table)
    if len(rows) < 2:
        return []
    header = [_clean(c) for c in rows[0]]
    cols = {h: i for i, h in enumerate(header)}
    if "Class" not in cols:
        return []
    no_key = next((k for k in ("No.", "No") if k in cols), None)
    if no_key is None:
        return []
    out: list[dict] = []
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        cls = _normalize_class(_clean(row[cols["Class"]]))
        if cls is None:
            continue
        out.append(
            {
                "race_class": cls,
                "car_number": _clean(row[cols[no_key]]),
                "entrant": (
                    _clean(row[cols["Entrant"]]) if "Entrant" in cols else ""
                ),
                "driver": (
                    _clean(row[cols["Driver"]]) if "Driver" in cols else ""
                ),
                "time": _clean(row[cols["Time"]]) if "Time" in cols else "",
            }
        )
    return out


def parse_qualifying_classification(soup: BeautifulSoup) -> list[dict]:
    """Walk the 'Qualifying results' table and return per-car rows with
    class, grid position, qualifying lap time, and hyperpole lap time."""
    h = next(
        (
            x
            for x in soup.find_all(["h2", "h3"])
            if x.get_text(" ", strip=True).lower().startswith("qualifying")
            and "result" in x.get_text(" ", strip=True).lower()
        ),
        None,
    )
    if h is None:
        return []
    table = h.find_next("table")
    if table is None or not isinstance(table, Tag):
        return []
    rows = expand_rowspan(table)
    if len(rows) < 2:
        return []
    header = [_clean(c) for c in rows[0]]
    cols = {h: i for i, h in enumerate(header)}
    pos_key = next((k for k in ("Pos.", "Pos") if k in cols), None)
    if pos_key is None or "Class" not in cols:
        return []
    no_key = next((k for k in ("No.", "No") if k in cols), None)
    if no_key is None:
        return []
    out: list[dict] = []
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        pos_raw = _clean(row[cols[pos_key]])
        if not pos_raw.isdigit():
            continue
        cls = _normalize_class(_clean(row[cols["Class"]]))
        if cls is None:
            continue
        out.append(
            {
                "race_class": cls,
                "position": int(pos_raw),
                "car_number": _clean(row[cols[no_key]]),
                "q_time": (
                    _clean(row[cols["Qualifying"]])
                    if "Qualifying" in cols
                    else ""
                ),
                "hp_time": (
                    _clean(row[cols["Hyperpole"]])
                    if "Hyperpole" in cols
                    else ""
                ),
                "grid": (
                    _clean(row[cols["Grid"]]) if "Grid" in cols else ""
                ),
            }
        )
    return out


# ---------------------------------------------------------------------------
# Domain parsing
# ---------------------------------------------------------------------------


def _extract_manufacturer(car_text: str) -> str:
    """Heuristic: first word(s) of the car's name. Handle multi-word brands."""
    for prefix in ("Aston Martin", "Mercedes-AMG", "Mercedes-Benz"):
        if car_text.startswith(prefix):
            return prefix
    return car_text.split()[0] if car_text else "Unknown"


def parse_entries(table: Tag, race_class: str) -> list[dict]:
    rows = expand_rowspan(table)
    if not rows:
        return []
    header = rows[0]
    cols = {h: i for i, h in enumerate(header)}

    if "Car" not in cols or "Drivers" not in cols:
        raise ValueError(
            f"missing required columns: {{'Car','Drivers'}} - {set(cols.keys())}"
        )
    entrant_key = next(
        (k for k in ("Entrant", "Entrant/Team") if k in cols), None
    )
    if entrant_key is None:
        raise ValueError("missing Entrant/Entrant-Team column")
    no_key = next((k for k in ("No.", "No") if k in cols), None)
    if no_key is None:
        raise ValueError("missing No./No column")

    entries: list[dict] = []
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        try:
            entry = {
                "entrant": row[cols[entrant_key]],
                "car": row[cols["Car"]],
                "engine": row[cols["Engine"]] if "Engine" in cols else "",
                "number": row[cols[no_key]],
                "driver": row[cols["Drivers"]],
                "rounds": row[cols["Rounds"]] if "Rounds" in cols else "",
                "race_class": race_class,
            }
        except IndexError:
            continue
        if not entry["driver"] or not entry["number"]:
            continue
        _validate_entry(entry, race_class)
        entries.append(entry)
    return entries


def _validate_entry(entry: dict[str, str], race_class: str) -> None:
    """Reject a malformed entry row before it can mutate season data.

    A source-table rowspan error most visibly turns a driver's name into the
    car number and the number into the driver's name.  Raising here is safer
    than silently dropping a car: the transaction remains untouched and the
    next source refresh can retry from the last known-good data.
    """
    number = entry["number"].strip()
    driver = entry["driver"].strip()
    limits = {
        "entrant": 200,
        "car": 100,
        "driver": 200,
        "rounds": 50,
    }
    for field, limit in limits.items():
        value = entry[field].strip()
        if len(value) > limit:
            raise SourceDataError(
                f"{race_class} entry has an overlong {field} "
                f"({len(value)} > {limit}): {value!r}"
            )
    if not _CAR_NUMBER_RE.fullmatch(number):
        raise SourceDataError(
            f"{race_class} entry has invalid car number {number!r} "
            f"for driver {driver!r}"
        )
    if driver.isdigit():
        raise SourceDataError(
            f"{race_class} entry has numeric driver {driver!r} "
            f"for car number {number!r}"
        )


def _parse_entry_groups(soup: BeautifulSoup) -> tuple[list[dict], dict[str, str]]:
    """Parse and validate every entry-list row before a season is cleared."""
    tables = find_entry_tables(soup)
    if not tables:
        raise SourceDataError("no entry tables found on season page")

    grouped: list[dict] = []
    driver_titles: dict[str, str] = {}
    for cls, table in tables:
        grouped.extend(group_by_car(parse_entries(table, cls)))
        # Driver-link map for portrait fetches — merged across all classes.
        for name, title in parse_driver_links(table).items():
            driver_titles.setdefault(name, title)
    if not grouped:
        raise SourceDataError("entry tables parsed zero cars")
    return grouped, driver_titles


def group_by_car(entries: list[dict]) -> list[dict]:
    """Collapse driver rows into per-car aggregates. Each driver carries
    the source 'Rounds' string so partial-season entries (e.g. Le Mans
    fourth driver) can be filtered downstream."""
    grouped: dict[tuple[str, str], dict] = {}
    for e in entries:
        key = (e["entrant"], e["number"])
        if key not in grouped:
            grouped[key] = {
                "entrant": e["entrant"],
                "car": e["car"],
                "engine": e["engine"],
                "number": e["number"],
                "race_class": e["race_class"],
                "drivers": [],
            }
        bucket = grouped[key]["drivers"]
        if not any(d["name"] == e["driver"] for d in bucket):
            bucket.append({"name": e["driver"], "rounds": e.get("rounds") or None})
    return list(grouped.values())


# ---- Calendar ----


_DATE_RANGE_RE = re.compile(
    r"^\s*(\d{1,2})(?:\s*[–\-]\s*(\d{1,2}))?\s+(\w+)(?:\s+(\d{4}))?\s*$"
)


def parse_date_range(text: str, year: int) -> tuple[date, date] | None:
    """Parse '19 April', '13–14 June', or '5 May 2018' into (start, end).
    Returns None if unparseable. Wikipedia super-season pages append the
    explicit year because rounds span the calendar boundary; a present
    year suffix overrides the page-level fallback."""
    m = _DATE_RANGE_RE.match(text)
    if m is None:
        return None
    d1 = int(m.group(1))
    d2 = int(m.group(2)) if m.group(2) else d1
    month_name = m.group(3)
    if month_name not in MONTHS:
        return None
    month = MONTHS[month_name]
    actual_year = int(m.group(4)) if m.group(4) else year
    return date(actual_year, month, d1), date(actual_year, month, d2)


def parse_calendar(table: Tag, year: int) -> list[dict]:
    """Returns rounds (excluding Prologue) with circuit, location, date range."""
    rows = expand_rowspan(table)
    if not rows:
        return []
    header = rows[0]
    cols = {h: i for i, h in enumerate(header)}
    # Different season pages use 'Rnd', 'Round', or 'Rnd.'.
    rnd_key = next((k for k in ("Rnd", "Rnd.", "Round") if k in cols), None)
    required = {"Race", "Circuit", "Location", "Date"}
    if rnd_key is None or not required.issubset(cols.keys()):
        raise ValueError(
            f"calendar missing columns; header={header}"
        )
    cols["Rnd"] = cols[rnd_key]

    out: list[dict] = []
    for row in rows[1:]:
        try:
            rnd_text = row[cols["Rnd"]]
            race_name = row[cols["Race"]]
            circuit_name = row[cols["Circuit"]]
            location = row[cols["Location"]]
            date_text = row[cols["Date"]]
        except IndexError:
            continue
        if not rnd_text.strip().isdigit():
            continue  # skip Prologue / non-round rows
        rng = parse_date_range(date_text, year)
        if rng is None:
            continue
        # Location often "City, Country" — last part is country
        country = None
        if "," in location:
            parts = [p.strip() for p in location.split(",")]
            country = COUNTRY_CODES.get(parts[-1])
        out.append({
            "round": int(rnd_text),
            "name": race_name,
            "circuit_name": circuit_name,
            "country": country,
            "date_start": rng[0],
            "date_end": rng[1],
        })
    return out


# ---- Race results (winners only) ----


_NO_RE = re.compile(r"^No\.\s+(\d+)\s+(.+)$")


def parse_calendar_urls(table: Tag) -> dict[int, str]:
    """From the season page's Calendar table, extract Race-name anchor
    hrefs per round. Useful for upcoming rounds whose schedule is on
    Wikipedia even though no race-report URL exists yet."""
    out: dict[int, str] = {}
    rows = table.find_all("tr")
    if not rows:
        return out
    headers = [
        _clean(c.get_text(" ", strip=True))
        for c in rows[0].find_all(["th", "td"])
    ]
    rnd_idx = next(
        (i for i, h in enumerate(headers) if h in ("Rnd", "Rnd.", "Round")),
        None,
    )
    race_idx = next(
        (i for i, h in enumerate(headers) if h == "Race"), None
    )
    if rnd_idx is None or race_idx is None:
        return out
    for tr in rows[1:]:
        cells = tr.find_all(["th", "td"])
        if len(cells) <= max(rnd_idx, race_idx):
            continue
        rnd_text = _clean(cells[rnd_idx].get_text(" ", strip=True))
        if not rnd_text.isdigit():
            continue
        a = cells[race_idx].find("a", href=True)
        if a is None:
            continue
        href = a["href"]
        if "redlink=1" in href or "action=edit" in href:
            continue
        if href.startswith("/wiki/"):
            href = "https://en.wikipedia.org" + href
        elif not href.startswith("http"):
            continue
        out[int(rnd_text)] = href
    return out


def parse_race_report_urls(table: Tag) -> dict[int, str]:
    """From the season page's 'Race results' table, extract each round's
    Wikipedia race-page URL (the 'Report' column anchor). Skips redlinks
    (pages that don't exist yet — e.g., upcoming rounds)."""
    out: dict[int, str] = {}
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        rnd_text = _clean(cells[0].get_text(" ", strip=True))
        if not rnd_text.isdigit():
            continue
        a = cells[-1].find("a", href=True)
        if a is None:
            continue
        href = a["href"]
        # Wikipedia redlinks point to an edit URL — skip future races.
        if "action=edit" in href or "redlink=1" in href:
            continue
        if href.startswith("/wiki/"):
            href = "https://en.wikipedia.org" + href
        elif not href.startswith("http"):
            continue
        out[int(rnd_text)] = href
    return out


def _normalize_class(raw: str) -> str | None:
    """Map free-form class labels (race-page Class column or page heading)
    onto our canonical class names. Covers every WEC class since 2012:
    HYPERCAR (LMH/LMDh), LMP1, LMP2, LMGT3, LMGTE_PRO, LMGTE_AM."""
    s = raw.strip().upper().replace(".", "").replace(" ", "").replace("-", "")
    if s in {"H", "HYPERCAR", "LMH", "LMDH"}:
        return "HYPERCAR"
    if s in {"GT3", "LMGT3"}:
        return "LMGT3"
    # 2014–2017 split LMP1 into LMP1-H (hybrid) and LMP1-L (privateer).
    # Treat both as plain LMP1 for our purposes.
    if s in {"LMP1", "LMP1H", "LMP1L"}:
        return "LMP1"
    if s == "LMP2":
        return "LMP2"
    if s in {"LMGTEPRO", "GTEPRO"}:
        return "LMGTE_PRO"
    if s in {"LMGTEAM", "GTEAM"}:
        return "LMGTE_AM"
    return None


def parse_race_classification(soup: BeautifulSoup) -> list[dict]:
    """Parse a single race page's classification table.

    Race pages use one combined table covering all classes; rows are sorted
    by overall position. Class column distinguishes Hypercar from LMGT3.
    Le Mans uses 'Official results' as the heading; other rounds use
    'Race' or 'Race results'.
    """
    # Prefer the most specific heading first. Le Mans pages put the
    # classification under 'Official results'; if we naively match 'Race'
    # we'd land on 'Championship standings after the race' instead.
    table = (
        find_table_by_heading(soup, "Official results")
        or find_table_by_heading(soup, "Race results")
        or find_table_by_heading(soup, "Race")
    )
    # Validate: the matched heading might be a championship-standings
    # table that just happens to contain 'race' in its text. Drop it if
    # the columns don't look like a classification.
    if table is not None:
        first_tr = table.find("tr")
        if first_tr is None:
            table = None
        else:
            hdrs = [
                _clean(h.get_text(" ", strip=True))
                for h in first_tr.find_all(["th", "td"])
            ]
            if "Class" not in hdrs or "Drivers" not in hdrs:
                table = None
    # Fall back to any wikitable that has Pos + Class + No. + Drivers
    if table is None:
        for t in soup.select("table.wikitable"):
            first_tr = t.find("tr")
            if first_tr is None:
                continue
            headers = [
                _clean(h.get_text(" ", strip=True))
                for h in first_tr.find_all(["th", "td"])
            ]
            if (
                any("Pos" in h for h in headers)
                and "Class" in headers
                and ("No." in headers or "No" in headers)
                and "Drivers" in headers
            ):
                table = t
                break
    if table is None:
        return []

    # Use newline separator so the multi-name Drivers cell stays parseable.
    rows = expand_rowspan(table, text_sep="\n")
    if not rows:
        return []
    header = [h.replace("\n", " ").strip() for h in rows[0]]
    cols = {h: i for i, h in enumerate(header)}

    pos_key = next((k for k in ("Pos", "Pos.") if k in cols), None)
    no_key = next((k for k in ("No.", "No") if k in cols), None)
    if pos_key is None or "Class" not in cols or no_key is None:
        return []

    def flatten(s: str) -> str:
        return s.replace("\n", " ").strip()

    out: list[dict] = []
    seen: set[tuple[int, str]] = set()
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        pos_raw = flatten(row[cols[pos_key]])
        if not pos_raw.isdigit():
            continue  # skip DSQ/DNF/etc. rows
        time_key = next(
            (k for k in ("Time/Retired", "Time / Retired", "Time") if k in cols),
            None,
        )
        laps_key = "Laps" if "Laps" in cols else None
        drivers_key = "Drivers" if "Drivers" in cols else None
        try:
            drivers_raw = row[cols[drivers_key]] if drivers_key else ""
            drivers_norm = (
                " / ".join(p.strip() for p in drivers_raw.split("\n") if p.strip())
                if drivers_raw
                else ""
            )
            entry = {
                "position": int(pos_raw),
                "class": flatten(row[cols["Class"]]),
                "number": flatten(row[cols[no_key]]),
                "laps": flatten(row[cols[laps_key]]) if laps_key else "",
                "gap": (
                    flatten(row[cols[time_key]]).rstrip("‡†*") if time_key else ""
                ),
                "drivers": drivers_norm,
            }
        except IndexError:
            continue
        # Wikipedia race tables sometimes split each entry across two rows
        # (drivers + crew details); dedupe by (position, car number).
        key = (entry["position"], entry["number"])
        if key in seen:
            continue
        seen.add(key)
        out.append(entry)
    return out


def parse_results_summary(table: Tag) -> dict[int, dict]:
    """Extract winning car number + team for each round, per class.

    Wikipedia lays out two logical rows per round: one with "No. X TeamName"
    in the winner column and one with the driver crew names. We only pull
    car number + team since drivers are derived from car_drivers.
    """
    rows = expand_rowspan(table)
    if not rows:
        return {}
    header = rows[0]
    # Header capitalization + class set vary across season pages (Hypercar
    # winners / LMP1 winners / LMGTE Pro winners / etc). Discover any
    # column ending in 'winners' and map it to a canonical class.
    lower_to_idx = {h.lower(): i for i, h in enumerate(header)}
    rnd_key = next(
        (lower_to_idx[k] for k in ("rnd.", "rnd") if k in lower_to_idx), None
    )
    if rnd_key is None:
        return {}
    class_cols: list[tuple[str, int]] = []
    for raw, idx in lower_to_idx.items():
        if not raw.endswith(" winners"):
            continue
        cls = _normalize_class(raw[: -len(" winners")])
        if cls is not None:
            class_cols.append((cls, idx))
    if not class_cols:
        return {}

    out: dict[int, dict] = {}
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        rnd_text = row[rnd_key]
        if not rnd_text.strip().isdigit():
            continue
        rnd_num = int(rnd_text)
        bucket = out.setdefault(rnd_num, {})
        for cls, idx in class_cols:
            cell = row[idx].strip()
            m = _NO_RE.match(cell)
            if m:
                bucket[cls] = {
                    "car_number": m.group(1),
                    "team_name": m.group(2).strip(),
                }
    return out


# ---- Standings ----


def _resolve_points_col(cols: dict[str, int]) -> int | None:
    """Older standings tables use 'Total points' or 'Total' instead of
    'Points'."""
    for k in ("Points", "Total points", "Total"):
        if k in cols:
            return cols[k]
    return None


def _resolve_pos_col(cols: dict[str, int]) -> int | None:
    for k in ("Pos.", "Pos"):
        if k in cols:
            return cols[k]
    return None


def parse_standings_drivers(table: Tag, race_class: str) -> list[dict]:
    """Returns rows with position/driver/points. Skip footers/legend rows."""
    rows = expand_rowspan(table)
    if not rows:
        return []
    header = rows[0]
    cols = {h: i for i, h in enumerate(header)}
    if "Driver" not in cols:
        return []
    pts_idx = _resolve_points_col(cols)
    pos_idx = _resolve_pos_col(cols)
    if pts_idx is None or pos_idx is None:
        return []

    out: list[dict] = []
    # A driver who changed cars may span multiple rows. Keep shared
    # positions (co-drivers) but never count an expanded rowspan twice.
    seen: dict[str, tuple[int, float]] = {}
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        pos_raw = row[pos_idx]
        if not pos_raw.strip().isdigit():
            continue
        try:
            pts = float(row[pts_idx].replace(",", ""))
        except (ValueError, IndexError):
            continue
        name = row[cols["Driver"]]
        score = (int(pos_raw), pts)
        if name in seen:
            if seen[name] != score:
                raise SourceDataError(f"conflicting {race_class} standings for {name}")
            continue
        seen[name] = score
        out.append({
            "position": score[0],
            "name": name,
            "race_class": race_class,
            "points": pts,
        })
    return out


def _dedupe_standings(rows: list[dict]) -> list[dict]:
    """Wikipedia manufacturer/team standings often emit two consecutive rows per
    entity (one for finish positions, one for points scored). Both expand to
    the same data after rowspan resolution. Keep only the first occurrence."""
    seen: set[tuple] = set()
    out: list[dict] = []
    for r in rows:
        # Include car_number in the dedupe key so a team running two cars
        # (e.g., LMGT3 Team WRT #46 and #69) keeps both rows.
        key = (r["position"], r["name"], r.get("car_number"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def parse_standings_manufacturers(table: Tag, race_class: str) -> list[dict]:
    rows = expand_rowspan(table)
    if not rows:
        return []
    header = rows[0]
    cols = {h: i for i, h in enumerate(header)}
    if "Manufacturer" not in cols:
        return []
    pts_idx = _resolve_points_col(cols)
    pos_idx = _resolve_pos_col(cols)
    if pts_idx is None or pos_idx is None:
        return []
    out: list[dict] = []
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        pos_raw = row[pos_idx]
        if not pos_raw.strip().isdigit():
            continue
        try:
            pts = float(row[pts_idx].replace(",", ""))
        except (ValueError, IndexError):
            continue
        out.append({
            "position": int(pos_raw),
            "name": row[cols["Manufacturer"]],
            "race_class": race_class,
            "points": pts,
        })
    return _dedupe_standings(out)


def parse_standings_teams(table: Tag, race_class: str) -> list[dict]:
    rows = expand_rowspan(table)
    if not rows:
        return []
    header = rows[0]
    cols = {h: i for i, h in enumerate(header)}
    if "Team" not in cols:
        return []
    pts_idx = _resolve_points_col(cols)
    pos_idx = _resolve_pos_col(cols)
    if pts_idx is None or pos_idx is None:
        return []
    out: list[dict] = []
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        pos_raw = row[pos_idx]
        if not pos_raw.strip().isdigit():
            continue
        try:
            pts = float(row[pts_idx].replace(",", ""))
        except (ValueError, IndexError):
            continue
        out.append({
            "position": int(pos_raw),
            "name": row[cols["Team"]],
            "car_number": (
                row[cols["Car"]].strip() if "Car" in cols else None
            ),
            "race_class": race_class,
            "points": pts,
        })
    return _dedupe_standings(out)


# ---------------------------------------------------------------------------
# DB write
# ---------------------------------------------------------------------------


def _clear_season(db: Session, season_id: int) -> None:
    """Clear season-scoped rows that get rebuilt from scratch each ingest.
    `events` are intentionally preserved — their primary keys appear in
    user-facing URLs (/races/{id}, OG image links, share-card hash) so
    deleting + recreating them on every cron run would silently 404 every
    bookmark. Events get upserted-in-place by (season, round)."""
    # Standings (FK: events.id via after_event_id)
    db.execute(
        delete(models.StandingDriver).where(
            models.StandingDriver.season_id == season_id
        )
    )
    db.execute(
        delete(models.StandingTeam).where(
            models.StandingTeam.season_id == season_id
        )
    )
    db.execute(
        delete(models.StandingManufacturer).where(
            models.StandingManufacturer.season_id == season_id
        )
    )
    # Session results (via cars in season). Session rows themselves are
    # intentionally preserved: their ids are consumed by cached race pages
    # and must remain stable across the hourly ingest.
    car_ids_subq = select(models.Car.id).where(models.Car.season_id == season_id)
    db.execute(
        delete(models.SessionResult).where(
            models.SessionResult.car_id.in_(car_ids_subq)
        )
    )
    # Pit-stop events reference both sessions and cars. Sessions stay stable,
    # but the season's cars are rebuilt below, so dependent pit rows must go.
    event_ids_subq = select(models.Event.id).where(
        models.Event.season_id == season_id
    )
    session_ids_subq = select(models.Session.id).where(
        models.Session.event_id.in_(event_ids_subq)
    )
    db.execute(
        delete(models.PitStopEvent).where(
            models.PitStopEvent.session_id.in_(session_ids_subq)
        )
    )
    # Cars + car_drivers (events stay)
    db.execute(
        delete(models.CarDriver).where(models.CarDriver.season_id == season_id)
    )
    # Retain stable car IDs and per-entry images. _ingest_entries updates
    # matching entries and prunes cars no longer present after parsing.
    db.flush()


def _upsert_circuit(db: Session, name: str, country: str | None) -> models.Circuit:
    fallback_country, fallback_length = CIRCUIT_INFO.get(name, (None, 0.0))
    resolved_country = (country if country and country != "UNK" else fallback_country) or "UNK"
    obj = db.query(models.Circuit).filter_by(name=name).first()
    if obj is None:
        obj = models.Circuit(
            name=name, country=resolved_country, length_km=fallback_length
        )
        db.add(obj)
        db.flush()
        return obj
    if obj.country in (None, "UNK") and resolved_country != "UNK":
        obj.country = resolved_country
    if not obj.length_km and fallback_length:
        obj.length_km = fallback_length
    return obj


def _ingest_calendar(
    soup: BeautifulSoup, db: Session, season_id: int, year: int
) -> int:
    """Upsert events by (season_id, round) so their primary keys stay
    stable across re-ingests. Wikipedia occasionally renames a round
    (sponsor changes) or shifts the date — those get applied to the
    existing row rather than spawning a new event."""
    # Recent seasons use 'Calendar', older ones used 'Schedule'.
    table = find_table_by_heading(soup, "Calendar") or find_table_by_heading(
        soup, "Schedule"
    )
    if table is None:
        raise ValueError("Calendar table missing; refusing to replace season")
    rounds = parse_calendar(table, year=year)
    round_numbers = [rd["round"] for rd in rounds]
    if not rounds or len(set(round_numbers)) != len(round_numbers):
        raise ValueError("Empty or duplicate calendar rounds; refusing to replace season")
    seen_rounds: set[int] = set()
    for rd in rounds:
        circuit = _upsert_circuit(db, rd["circuit_name"], rd["country"])
        ev = (
            db.query(models.Event)
            .filter_by(season_id=season_id, round=rd["round"])
            .first()
        )
        if ev is None:
            db.add(
                models.Event(
                    season_id=season_id,
                    circuit_id=circuit.id,
                    round=rd["round"],
                    name=rd["name"],
                    date_start=rd["date_start"],
                    date_end=rd["date_end"],
                    format=None,
                )
            )
        else:
            if ev.circuit_id != circuit.id:
                ev.poster_url = None
            ev.circuit_id = circuit.id
            ev.name = rd["name"]
            ev.date_start = rd["date_start"]
            ev.date_end = rd["date_end"]
        seen_rounds.add(rd["round"])
    # Drop events for rounds the season page no longer lists (rare, but
    # keeps the calendar honest if a round is cancelled mid-season).
    stale = (
        db.query(models.Event)
        .filter(models.Event.season_id == season_id)
        .filter(~models.Event.round.in_(seen_rounds))
        .all()
    )
    for ev in stale:
        # Results and pit stops were cleared by _clear_season. Sessions are
        # preserved for valid events, but must be removed with a cancelled
        # round before its Event parent can be deleted.
        db.execute(delete(models.BopAdjustment).where(models.BopAdjustment.event_id == ev.id))
        db.execute(
            delete(models.Session).where(models.Session.event_id == ev.id)
        )
        db.delete(ev)
    db.flush()
    return len(rounds)


def _ingest_entries(
    db: Session,
    season_id: int,
    race_class_ids: dict[str, int],
    grouped: list[dict],
    driver_titles: dict[str, str],
) -> tuple[int, int]:
    car_drivers_count = 0
    existing = {(c.number, c.race_class_id): c for c in db.query(models.Car)
                .filter_by(season_id=season_id).all()}
    retained = set()
    for entry in grouped:
        manuf = upsert_manufacturer(db, _extract_manufacturer(entry["car"]))
        if not manuf.logo_url:
            logo = fetch_manufacturer_logo(manuf.name)
            if logo:
                manuf.logo_url = logo
        team = upsert_team(db, entry["entrant"], manufacturer_id=manuf.id)
        car_model = upsert_car_model(
            db, entry["car"], manufacturer_id=manuf.id
        )
        key = (entry["number"], race_class_ids[entry["race_class"]])
        car = existing.get(key)
        if car is None:
            car = models.Car(season_id=season_id, number=key[0],
                             race_class_id=key[1], team_id=team.id)
            db.add(car)
            existing[key] = car
        car.team_id = team.id
        car.is_guest = False
        car.model = entry["car"]
        car.car_model_id = car_model.id
        db.flush()
        retained.add(car.id)
        for driver_info in entry["drivers"]:
            driver = upsert_driver(db, driver_info["name"])
            if not driver.photo_url:
                title = driver_titles.get(driver_info["name"])
                if title:
                    photo = fetch_driver_photo(title)
                    if photo:
                        driver.photo_url = photo
            db.add(
                models.CarDriver(
                    car_id=car.id,
                    driver_id=driver.id,
                    season_id=season_id,
                    rounds=driver_info.get("rounds"),
                )
            )
            car_drivers_count += 1
    db.execute(delete(models.Car).where(models.Car.season_id == season_id,
                                        models.Car.is_guest.is_(False),
                                        models.Car.id.not_in(retained)))
    db.flush()
    return len(grouped), car_drivers_count


def _ingest_results_summary(
    soup: BeautifulSoup, db: Session, season_id: int, race_class_ids: dict[str, int]
) -> int:
    """Create a RACE session per completed round and write the winner row.
    The detailed classification ingester replaces these with full grids
    when an individual race page is available."""
    table = find_table_by_heading(soup, "Race results")
    if table is None:
        return 0
    winners_per_round = parse_results_summary(table)
    inserted = 0
    for round_num, classes in winners_per_round.items():
        event = (
            db.query(models.Event)
            .filter_by(season_id=season_id, round=round_num)
            .first()
        )
        if event is None:
            continue
        session = _upsert_session(db, event.id, "RACE", None)
        for race_class, info in classes.items():
            car = (
                db.query(models.Car)
                .filter_by(
                    season_id=season_id,
                    number=info["car_number"],
                    race_class_id=race_class_ids[race_class],
                )
                .first()
            )
            if car is None:
                continue
            db.add(
                models.SessionResult(
                    session_id=session.id,
                    car_id=car.id,
                    position=1,
                    gap="—",
                )
            )
            inserted += 1
    db.flush()
    return inserted


def _upsert_session(
    db: Session, event_id: int, type_: str, start_time: datetime | None
) -> models.Session:
    sess = (
        db.query(models.Session)
        .filter_by(event_id=event_id, type=type_)
        .first()
    )
    if sess is None:
        sess = models.Session(
            event_id=event_id, type=type_, start_time=start_time
        )
        db.add(sess)
        db.flush()
    elif start_time is not None and sess.start_time != start_time:
        sess.start_time = start_time
    return sess


def _ingest_practice_session(
    race_soup: BeautifulSoup,
    db: Session,
    event_id: int,
    label: str,
    type_: str,
    season_id: int,
    race_class_ids: dict[str, int],
    start_time: datetime | None,
) -> int:
    table = _practice_table_for(race_soup, label)
    if table is None:
        return 0
    rows = parse_practice_fastest(table)
    if not rows:
        return 0
    session = _upsert_session(db, event_id, type_, start_time)
    db.execute(
        delete(models.SessionResult).where(
            models.SessionResult.session_id == session.id
        )
    )
    inserted = 0
    for r in rows:
        car = (
            db.query(models.Car)
            .filter_by(
                season_id=season_id,
                number=r["car_number"],
                race_class_id=race_class_ids[r["race_class"]],
            )
            .first()
        )
        if car is None:
            continue
        db.add(
            models.SessionResult(
                session_id=session.id,
                car_id=car.id,
                position=1,  # practice tables only list class-fastest
                best_lap=r["time"] or None,
                drivers=r["driver"] or None,
            )
        )
        inserted += 1
    return inserted


def _ingest_qualifying_session(
    race_soup: BeautifulSoup,
    db: Session,
    event_id: int,
    season_id: int,
    race_class_ids: dict[str, int],
    start_time: datetime | None,
) -> int:
    rows = parse_qualifying_classification(race_soup)
    if not rows:
        return 0
    session = _upsert_session(db, event_id, "Q", start_time)
    db.execute(
        delete(models.SessionResult).where(
            models.SessionResult.session_id == session.id
        )
    )
    inserted = 0
    for r in rows:
        car = (
            db.query(models.Car)
            .filter_by(
                season_id=season_id,
                number=r["car_number"],
                race_class_id=race_class_ids[r["race_class"]],
            )
            .first()
        )
        if car is None:
            continue
        q_lap = r.get("q_time") or None
        hp_lap = r.get("hp_time") or None
        # best_lap mirrors the grid-deciding lap so existing consumers
        # keep working even if they don't know about the new columns.
        best = hp_lap or q_lap
        db.add(
            models.SessionResult(
                session_id=session.id,
                car_id=car.id,
                # position = grid (the qualifying outcome the fan sees);
                # falls back to declared position if grid is missing.
                position=int(r["grid"]) if (r["grid"] or "").isdigit() else r["position"],
                best_lap=best,
                qualifying_lap=q_lap,
                hyperpole_lap=hp_lap,
            )
        )
        inserted += 1
    return inserted


def _ingest_race_classifications(
    soup: BeautifulSoup,
    db: Session,
    season_id: int,
    race_class_ids: dict[str, int],
) -> dict[int, int]:
    """For every round where a Wikipedia article exists (completed AND
    upcoming), fetch it once and harvest whatever's available — schedule,
    practice, qualifying, race classification. Returns per-round count of
    race-classified cars for the orchestrator summary."""
    # Race-report URLs only exist for completed rounds; calendar URLs
    # also cover upcoming weekends whose page has the schedule.
    results_table = find_table_by_heading(soup, "Race results")
    calendar_table = find_table_by_heading(soup, "Calendar") or find_table_by_heading(
        soup, "Schedule"
    )
    round_urls: dict[int, str] = {}
    if calendar_table is not None:
        round_urls.update(parse_calendar_urls(calendar_table))
    if results_table is not None:
        # Race-report URLs override calendar ones — they're more reliable
        # for finished rounds (article slug rarely diverges).
        round_urls.update(parse_race_report_urls(results_table))

    counts: dict[int, int] = {}
    for round_num, url in round_urls.items():
        event = (
            db.query(models.Event)
            .filter_by(season_id=season_id, round=round_num)
            .first()
        )
        if event is None:
            continue

        try:
            race_html = fetch_html(url)
        except Exception as exc:  # network/404
            print(f"  R{round_num}: failed to fetch {url} — {exc}")
            continue
        race_soup = BeautifulSoup(race_html, "lxml")

        # 1) Schedule — populates Session.start_time per type.
        circuit = (
            db.query(models.Circuit).filter_by(id=event.circuit_id).first()
        )
        circuit_tz = tz_for_circuit(circuit.name if circuit else None)
        race_year = event.date_start.year if event.date_start else 2026
        schedule = parse_session_schedule(race_soup, race_year, circuit_tz)
        type_to_start: dict[str, datetime] = dict(schedule)

        # 2) Practice 1 / 2 / 3 — fastest per class.
        for label, type_ in [
            ("Practice 1", "FP1"),
            ("Practice 2", "FP2"),
            ("Practice 3", "FP3"),
            ("Final practice", "FP3"),
        ]:
            _ingest_practice_session(
                race_soup,
                db,
                event.id,
                label,
                type_,
                season_id,
                race_class_ids,
                type_to_start.get(type_),
            )

        # 3) Qualifying — full grid.
        _ingest_qualifying_session(
            race_soup,
            db,
            event.id,
            season_id,
            race_class_ids,
            type_to_start.get("Q"),
        )
        qualifying_heading = race_soup.find(id="Qualifying")
        if qualifying_heading is not None:
            section = qualifying_heading.find_parent("section")
            text = section.get_text(" ", strip=True) if section else ""
            if re.search(r"Qualifying was cancel(?:led|ed) due to", text):
                cancelled = _upsert_session(db, event.id, "Q", type_to_start.get("Q"))
                cancelled.result_status = "cancelled"
                cancelled.result_source_url = url
                cancelled.results_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

        # 4) Race classification.
        rows = parse_race_classification(race_soup)
        if not rows:
            print(f"  R{round_num}: no classification table at {url}")
            continue

        session = _upsert_session(
            db, event.id, "RACE", type_to_start.get("RACE")
        )

        # Replace winner-only entries with detailed classification.
        db.execute(
            delete(models.SessionResult).where(
                models.SessionResult.session_id == session.id
            )
        )

        inserted = 0
        for r in rows:
            class_name = _normalize_class(r["class"])
            if class_name is None:
                continue
            car = (
                db.query(models.Car)
                .filter_by(
                    season_id=season_id,
                    number=r["number"],
                    race_class_id=race_class_ids[class_name],
                )
                .first()
            )
            if car is None:
                continue
            laps = int(r["laps"]) if r["laps"].isdigit() else None
            db.add(
                models.SessionResult(
                    session_id=session.id,
                    car_id=car.id,
                    position=r["position"],
                    laps=laps,
                    gap=r["gap"] or None,
                    drivers=r.get("drivers") or None,
                )
            )
            inserted += 1
        counts[round_num] = inserted
        print(f"  R{round_num}: classified {inserted} cars from {url}")
    db.flush()
    return counts


def _ingest_fiawec_schedule(db: Session, season_id: int, year: int) -> int:
    """For every event in the season, fetch fiawec.com's race page and
    upsert any FP1/FP2/FP3/Q/RACE Sessions whose start_time we don't
    already know. Returns the number of (event, session_type) entries
    filled in. Best-effort — failures are silent so a Wikipedia-driven
    ingest still succeeds when fiawec.com is unreachable."""
    try:
        from app.ingest.fiawec_schedule import (
            discover_race_slugs,
            fetch_schedule_for_event,
            is_session_time_within_event_window,
        )
    except Exception as exc:  # pragma: no cover
        print(f"  fiawec schedule import failed: {exc}")
        return 0
    try:
        slugs = discover_race_slugs(year)
    except Exception as exc:
        print(f"  fiawec slugs discovery failed: {exc}")
        return 0
    if not slugs:
        return 0
    events = (
        db.query(models.Event, models.Circuit)
        .join(models.Circuit, models.Event.circuit_id == models.Circuit.id)
        .filter(models.Event.season_id == season_id)
        .order_by(models.Event.round)
        .all()
    )
    filled = 0
    for ev, circuit in events:
        try:
            sched = fetch_schedule_for_event(ev.name, year, circuit.name, slugs)
        except Exception as exc:
            print(f"  fiawec R{ev.round} fetch failed: {exc}")
            continue
        for type_, dt in sched:
            if not is_session_time_within_event_window(
                ev.date_start, ev.date_end, dt
            ):
                print(
                    f"  fiawec R{ev.round} {type_}: ignored out-of-window "
                    f"timestamp {dt.isoformat()}"
                )
                continue
            sess = (
                db.query(models.Session)
                .filter_by(event_id=ev.id, type=type_)
                .first()
            )
            if sess is None:
                sess = models.Session(
                    event_id=ev.id, type=type_, start_time=dt
                )
                db.add(sess)
                filled += 1
            elif sess.start_time != dt:
                # Wikipedia may already have set a time; trust fiawec.com
                # as the more authoritative source.
                sess.start_time = dt
                filled += 1
    db.flush()
    return filled


def _last_completed_event_id(db: Session, season_id: int) -> int | None:
    ev = (
        db.query(models.Event)
        .outerjoin(models.Session, (models.Session.event_id == models.Event.id)
                   & (models.Session.type == "RACE"))
        .filter(
            models.Event.season_id == season_id,
            completed_race_filter(),
        )
        .order_by(models.Event.round.desc())
        .first()
    )
    return ev.id if ev else None


_CLASS_HEADING_KEYWORDS: dict[str, list[str]] = {
    "HYPERCAR": ["hypercar"],
    "LMP1": ["lmp1"],
    "LMP2": ["lmp2"],
    "LMGT3": ["lmgt3"],
    "LMGTE_PRO": ["lmgte pro", "gte pro"],
    "LMGTE_AM": ["lmgte am", "gte am"],
}


def _find_standings_tables_for(
    soup: BeautifulSoup, kind: str, top_class: str | None = None
) -> dict[str, Tag]:
    """Discover standings tables on a season page by walking every wikitable
    and asking 'does its preceding heading mention this class + this kind?'.
    Past seasons used many trophy names ('Endurance Trophy for LMP2 Drivers',
    'LMP1 Trophy', 'World Cup for ...') so name-matching needs to be loose.

    `kind` is one of 'drivers', 'manufacturers', 'teams'. `top_class` is the
    top-tier class for this season (e.g. 'LMP1' before 2021, 'HYPERCAR' from
    2021 on) — used as a fallback when a heading is just 'World Endurance
    Drivers' Championship' with no class keyword."""
    out: dict[str, Tag] = {}
    for table in soup.select("table.wikitable"):
        h = table.find_previous(["h2", "h3", "h4"])
        if h is None:
            continue
        text = h.get_text(" ", strip=True).lower()
        if kind not in text:
            continue
        first_row = table.find("tr")
        if first_row is None:
            continue
        columns = {_clean(cell.get_text(" ", strip=True))
                   for cell in first_row.find_all(["th", "td"], recursive=False)}
        column = {"drivers": "Driver", "teams": "Team", "manufacturers": "Manufacturer"}[kind]
        if column not in columns or (kind == "teams" and "Driver" in columns):
            continue
        if "pro/am" in text or (kind == "drivers" and "private" in text):
            continue  # subclass trophies are not the overall championship
        cls = next((cls for cls, keywords in _CLASS_HEADING_KEYWORDS.items()
                    if any(k in text for k in keywords)), None)
        if cls is None and re.search(r"\b(?:lm)?gte?\b", text):
            # A GT world title can include both Pro and Am crews. It is
            # neither a prototype title nor an individual on-track class.
            cls = "GTE"
        # 2012–2016 used "World Endurance Drivers' / Manufacturers' Championship"
        # (or just "Drivers' World Championship" in 2012) with no class keyword
        # to mean the top class. Recognize either pattern as a fallback to
        # the season's top class.
        if (
            cls is None
            and top_class is not None
            and "championship" in text
            and ("world endurance" in text or "world champion" in text)
        ):
            cls = top_class
        if cls is not None:
            out.setdefault(cls, table)
    return out


def _ingest_standings(
    soup: BeautifulSoup,
    db: Session,
    season_id: int,
    race_class_ids: dict[str, int],
    year: int,
) -> dict[str, int]:
    after_event_id = _last_completed_event_id(db, season_id)
    # Top-tier class flipped from LMP1 to Hypercar in 2021.
    top_class = "HYPERCAR" if year >= 2021 else "LMP1"
    strict = year == current_utc_year() and after_event_id is not None

    counts = {"drivers": 0, "manufacturers": 0, "teams": 0}

    driver_tables = _find_standings_tables_for(soup, "drivers", top_class)
    manufacturer_tables = _find_standings_tables_for(
        soup, "manufacturers", top_class
    )
    team_tables = _find_standings_tables_for(soup, "teams", top_class)
    if "GTE" in driver_tables or "GTE" in manufacturer_tables:
        race_class_ids = {**race_class_ids, "GTE": get_or_create_race_class(db, "GTE").id}

    # Once a round has finished, silently accepting a source-page layout
    # change would commit an empty championship table after `_clear_season`.
    # Abort instead so the caller can roll the transaction back and retain
    # the last known-good standings.
    if strict and not (
        driver_tables or manufacturer_tables or team_tables
    ):
        raise RuntimeError(
            f"no standings tables found for completed {year} season data"
        )

    # The modern WEC championship structure is unambiguous: Hypercar has
    # drivers + manufacturers, while LMGT3 has drivers + per-car teams.
    # Check each active class independently so losing just one heading to a
    # source-page markup change cannot commit an otherwise plausible-looking
    # partial standings response.
    if strict:
        active_classes = {
            name
            for (name,) in (
                db.query(models.RaceClass.name)
                .join(
                    models.Car,
                    models.Car.race_class_id == models.RaceClass.id,
                )
                .filter(models.Car.season_id == season_id)
                .distinct()
                .all()
            )
        }
        required_tables: dict[str, set[str]] = {
            "drivers": set(),
            "manufacturers": set(),
            "teams": set(),
        }
        if "HYPERCAR" in active_classes:
            required_tables["drivers"].add("HYPERCAR")
            required_tables["manufacturers"].add("HYPERCAR")
        if "LMGT3" in active_classes:
            required_tables["drivers"].add("LMGT3")
            required_tables["teams"].add("LMGT3")

        discovered_tables = {
            "drivers": set(driver_tables),
            "manufacturers": set(manufacturer_tables),
            "teams": set(team_tables),
        }
        missing_tables = [
            f"{cls} {kind}"
            for kind, classes in required_tables.items()
            for cls in sorted(classes - discovered_tables[kind])
        ]
        if missing_tables:
            raise RuntimeError(
                "missing required standings tables: "
                + ", ".join(missing_tables)
            )

    def parsed_rows(kind: str, cls: str, table: Tag) -> list[dict]:
        parser = {
            "drivers": parse_standings_drivers,
            "manufacturers": parse_standings_manufacturers,
            "teams": parse_standings_teams,
        }[kind]
        rows = parser(table, cls)
        if not rows and strict:
            raise RuntimeError(
                f"{year} {cls} {kind} standings table parsed zero rows"
            )
        if cls not in race_class_ids:
            raise RuntimeError(
                f"race class {cls!r} is missing while ingesting standings"
            )
        return rows

    # Drivers — every (class, table) pair we can locate.
    for cls, table in driver_tables.items():
        for row in parsed_rows("drivers", cls, table):
            driver = (
                db.query(models.Driver).filter_by(name=row["name"]).first()
            )
            if driver is None:
                if strict:
                    raise RuntimeError(
                        f"unmapped {cls} standings driver: {row['name']!r}"
                    )
                continue
            db.add(
                models.StandingDriver(
                    season_id=season_id,
                    driver_id=driver.id,
                    race_class_id=race_class_ids[cls],
                    after_event_id=after_event_id,
                    position=row["position"],
                    points=row["points"],
                )
            )
            counts["drivers"] += 1

    # Manufacturers
    for cls, table in manufacturer_tables.items():
        for row in parsed_rows("manufacturers", cls, table):
            manuf = (
                db.query(models.Manufacturer)
                .filter_by(name=row["name"])
                .first()
            )
            if manuf is None:
                if strict:
                    raise RuntimeError(
                        f"unmapped {cls} standings manufacturer: {row['name']!r}"
                    )
                continue
            db.add(
                models.StandingManufacturer(
                    season_id=season_id,
                    manufacturer_id=manuf.id,
                    race_class_id=race_class_ids[cls],
                    after_event_id=after_event_id,
                    position=row["position"],
                    points=row["points"],
                )
            )
            counts["manufacturers"] += 1

    # Teams
    for cls, table in team_tables.items():
        for row in parsed_rows("teams", cls, table):
            team = db.query(models.Team).filter_by(name=row["name"]).first()
            if team is None:
                if strict:
                    raise RuntimeError(
                        f"unmapped {cls} standings team: {row['name']!r}"
                    )
                continue
            db.add(
                models.StandingTeam(
                    season_id=season_id,
                    team_id=team.id,
                    race_class_id=race_class_ids[cls],
                    after_event_id=after_event_id,
                    position=row["position"],
                    points=row["points"],
                    car_number=row.get("car_number"),
                )
            )
            counts["teams"] += 1

    db.flush()
    return counts


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


@source_snapshot
def ingest(year: int = DEFAULT_YEAR, url: str = DEFAULT_URL) -> dict:
    import structlog
    from app.ingest.public_cache import stage_public_cache
    from app.logging import configure_logging

    configure_logging()
    log = structlog.get_logger(__name__)
    log.info("ingest_started", year=year, url=url)
    html = fetch_html(url)
    soup = BeautifulSoup(html, "lxml")
    # Validate the untrusted source before opening a transaction that clears
    # current season rows.  A layout change now preserves the previous data
    # instead of failing halfway through a database insert.
    entry_groups, driver_titles = _parse_entry_groups(soup)

    # Helpers historically commit independently. Bind them to savepoints so
    # those commits cannot publish half a rebuilt season to API readers.
    connection = engine.connect()
    transaction = connection.begin()
    db = SessionLocal(bind=connection, join_transaction_mode="create_savepoint")
    db.info["require_official_timing"] = True
    try:
        season = get_or_create_season(db, year)
        previous_event_ids = set(db.scalars(select(models.Event.id).where(models.Event.season_id == season.id)))
        def timing_counts():
            return dict(db.query(models.SessionResult.session_id, func.count(models.SessionResult.id))
                        .join(models.Session, models.SessionResult.session_id == models.Session.id)
                        .join(models.Event, models.Session.event_id == models.Event.id)
                        .filter(models.Event.season_id == season.id)
                        .group_by(models.SessionResult.session_id).all())
        previous_counts = timing_counts()
        for name in (
            "HYPERCAR",
            "LMP1",
            "LMP2",
            "LMGT3",
            "LMGTE_PRO",
            "LMGTE_AM",
        ):
            get_or_create_race_class(db, name)
        race_class_ids = {
            rc.name: rc.id for rc in db.query(models.RaceClass).all()
        }

        _clear_season(db, season.id)

        events_n = _ingest_calendar(soup, db, season.id, year)
        cars_n, car_drivers_n = _ingest_entries(
            db,
            season.id,
            race_class_ids,
            entry_groups,
            driver_titles,
        )
        from app.ingest.event_entries import enrich_event_entries
        guest_entries_n = enrich_event_entries(db, season.id, year)
        winners_n = _ingest_results_summary(
            soup, db, season.id, race_class_ids
        )
        classified = _ingest_race_classifications(
            soup, db, season.id, race_class_ids
        )
        after_event_id = _last_completed_event_id(db, season.id)
        if (year >= 2026 or year == current_utc_year()) and after_event_id is not None:
            # The current official FIA page is server-rendered and carries
            # the authoritative championship tables, including zero-point
            # entrants and manufacturer-specific eligibility rules.
            from app.ingest.fiawec_standings import ingest_fiawec_standings

            standings_counts = ingest_fiawec_standings(
                db,
                season.id,
                year,
                after_event_id,
            )
        else:
            # Historical FIA pages are not consistently available, so older
            # seasons continue to use their archived Wikipedia tables.
            standings_counts = _ingest_standings(
                soup, db, season.id, race_class_ids, year
            )
        # Supplement with fiawec.com schedule for any sessions whose
        # start_time we couldn't pull from Wikipedia (typically upcoming
        # rounds whose Wikipedia article is still a stub).
        fiawec_filled = _ingest_fiawec_schedule(db, season.id, year)
        # Annotate Q sessions with the actual driver per car using Al
        # Kamel's analysis CSVs. Reject unavailable published timing rather
        # than replace good records with an incomplete season rebuild.
        try:
            from app.ingest.alkamel import (
                enrich_qualifying_drivers,
                enrich_race_results,
                enrich_session_weather,
                ingest_practice_results,
            )

            alkamel_drivers_n = enrich_qualifying_drivers(
                db, season.id, year
            )
            alkamel_practice_n = ingest_practice_results(
                db, season.id, year
            )
            alkamel_race_n = enrich_race_results(db, season.id, year)
            if year < current_utc_year():
                from app.ingest.alkamel import archive_starts, fill_archive_starts, _season_param_for_year
                key = _season_param_for_year(year)
                if key:
                    weekends = archive_starts(key)
                    for event in db.query(models.Event).filter_by(season_id=season.id):
                        sessions = db.query(models.Session).filter_by(event_id=event.id, start_time=None)
                        fill_archive_starts(event, sessions, weekends.get(event.round, {}))
            alkamel_weather_n = enrich_session_weather(db, season.id, year)
        except Exception as exc:  # pragma: no cover - network
            # Wikipedia was rebuilt above; accepting a failed official pass
            # would replace good timing with incomplete fallback records.
            raise SourceDataError("Official timing refresh failed; previous season retained") from exc

        # Optional profile metadata is independent of result validity and
        # refreshes weekly rather than on every timing poll.
        try:
            from app.ingest.fiawec_profiles import enrich_driver_profiles

            if year == current_utc_year():
                enrich_driver_profiles(db, year)
                from app.ingest.guest_profiles import enrich_guest_profiles
                enrich_guest_profiles(db, year)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("driver_profiles_unavailable", error=str(exc))

        # Mirror FIA-blessed asset URLs (manufacturer logos, car
        # renders, circuit maps) into the DB. Pure URL refresh — no
        # downloads, no migrations.
        try:
            from app.ingest.fiawec_assets import ingest_fiawec_assets

            fiawec_assets = ingest_fiawec_assets(db, year)
        except Exception as exc:  # pragma: no cover
            print(f"  fiawec asset refresh skipped: {exc}")
            fiawec_assets = {
                "manufacturer_logos": 0,
                "car_renders": 0,
                "per_car_renders": 0,
                "circuits": 0,
                "posters": 0,
            }

        db.commit()
        refreshed_counts = timing_counts()
        if any(refreshed_counts.get(sid, 0) < count for sid, count in previous_counts.items()):
            raise SourceDataError("Timing coverage decreased; previous season retained for review")
        stage_public_cache(db, year, previous_event_ids=previous_event_ids, include_catalog=True)
        db.commit()
        transaction.commit()
        summary = {
            "events": events_n,
            "cars": cars_n,
            "car_drivers": car_drivers_n,
            "guest_entries": guest_entries_n,
            "winners": winners_n,
            "classified_rounds": len(classified),
            "classified_total": sum(classified.values()),
            "standings_drivers": standings_counts["drivers"],
            "standings_manufacturers": standings_counts["manufacturers"],
            "standings_teams": standings_counts["teams"],
            "fiawec_schedule_filled": fiawec_filled,
            "alkamel_qualifying_drivers": alkamel_drivers_n,
            "alkamel_practice_rows": alkamel_practice_n,
            "alkamel_race_rows": alkamel_race_n,
            "alkamel_weather_sessions": alkamel_weather_n,
            "fiawec_manufacturer_logos": fiawec_assets["manufacturer_logos"],
            "fiawec_car_renders": fiawec_assets["car_renders"],
            "fiawec_per_car_renders": fiawec_assets["per_car_renders"],
            "fiawec_circuits": fiawec_assets["circuits"],
            "fiawec_posters": fiawec_assets["posters"],
        }
        log.info("ingest_completed", **summary)
        return summary
    except Exception:
        db.rollback()
        transaction.rollback()
        raise
    finally:
        db.close()
        connection.close()


def main() -> None:
    """CLI: `python -m app.ingest.wikipedia [year] [url]`. Either or both
    optional. With `year` only, the URL is derived from the year. With
    `url` only, year stays the default — passing both is the safest
    when the article slug doesn't match the year."""
    year = DEFAULT_YEAR
    url = DEFAULT_URL
    if len(sys.argv) > 1:
        first = sys.argv[1]
        if first.isdigit():
            year = int(first)
            url = url_for_year(year)
        else:
            url = first
    if len(sys.argv) > 2:
        url = sys.argv[2]
    # Railway's hourly cron gets adaptive race-week behavior without changing
    # the shared railway.toml used by the API service. Explicit CLI arguments
    # remain one-shot so backfills and local maintenance never enter a loop.
    if len(sys.argv) == 1:
        from app.ingest.scheduled import (
            adaptive_scheduler_enabled,
            run_scheduled_ingest,
        )

        if adaptive_scheduler_enabled():
            run_scheduled_ingest(
                year=year,
                url=url,
                ingest_once=ingest,
            )
            return
    ingest(year=year, url=url)
    from app.ingest.public_cache import deliver_public_cache
    deliver_public_cache()


if __name__ == "__main__":
    main()
