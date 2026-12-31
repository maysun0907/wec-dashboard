"""Scrape per-session driver attribution from Al Kamel timing CSVs.

The WEC results portal publishes official lap-by-lap data through
files.alkamelcloud.com. Older seasons also use the legacy portal's
HTML listings. The Wikipedia qualifying tables only carry the lap
*time*; Al Kamel's Analysis CSVs include DRIVER_NAME for every recorded
lap, which lets us identify who actually drove Q1 vs the Hyperpole
shootout for each car.

Pipeline:

    season form  →  event slug  →  session folder URL
        →  Classification CSV (best lap per car)
        →  Analysis CSV (lap-by-lap with driver)
        →  pick the lap matching the official best time
        →  that row's DRIVER_NAME is the session driver

The Q sessions in our DB are stored as a single row per car with both
qualifying_lap and hyperpole_lap populated. Al Kamel publishes Q1 and
Hyperpole as separate sessions, so we update the same row from two
different CSV pairs.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from html import escape
from typing import Iterable
from urllib.parse import quote, unquote, urlencode, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session, joinedload

from app import models
from app.race_state import is_classified
from app.circuit_tz import tz_for_circuit
from app.ingest.snapshot import documents
from app.ingest.change_detection import fetch_text


def _timestamp_to_utc(stamp: str, circuit_tz: str | None) -> datetime | None:
    """Parse Al Kamel's `YYYYMMDDHHMM` folder prefix as circuit-local
    time and return a naive UTC datetime."""
    try:
        local = datetime.strptime(stamp, "%Y%m%d%H%M")
    except ValueError:
        return None
    tz = ZoneInfo(circuit_tz) if circuit_tz else ZoneInfo("UTC")
    return (
        local.replace(tzinfo=tz)
        .astimezone(ZoneInfo("UTC"))
        .replace(tzinfo=None)
    )


def _weekend_start(event: models.Event, stamp: str, timezone_name: str | None) -> datetime:
    from app.ingest.fiawec_schedule import is_session_time_within_event_window

    start = _timestamp_to_utc(stamp, timezone_name)
    if start is None or not is_session_time_within_event_window(event.date_start, event.date_end, start):
        raise ValueError(f"Timing outside event {event.id}: {stamp}")
    return start

USER_AGENT = "wec-dashboard/0.1 (open-source dashboard for FIA WEC fans)"
BASE = "https://fiawec.alkamelsystems.com"
CLOUD = "https://files.alkamelcloud.com"
CLOUD_INDEX = f"{CLOUD}/wec/manifests/results.json"


def _cloud_url(value: str, *, manifest: bool = False) -> str:
    url = urlsplit(value)
    path = unquote(url.path).lstrip("/")
    prefix = "wec/manifests/" if manifest else "wec/results/"
    if (url.scheme not in ("", "https") or url.netloc not in ("", "files.alkamelcloud.com")
            or url.query or url.fragment or not path.startswith(prefix)
            or any(part in (".", "..") for part in path.split("/"))):
        raise ValueError("Unexpected Al Kamel cloud document URL")
    return f"{CLOUD}/{quote(path, safe='/')}"


def _cloud_seasons() -> list[dict]:
    data = json.loads(_fetch(CLOUD_INDEX))
    if data.get("type") != "seasons_index" or not isinstance(data.get("seasons"), list):
        raise ValueError("Invalid Al Kamel season index")
    return data["seasons"]


def _cloud_paths(season: str) -> list[str]:
    entry = next((row for row in _cloud_seasons() if row.get("id") == season), None)
    if entry is None:
        raise ValueError(f"Al Kamel season missing: {season}")
    data = json.loads(_fetch(_cloud_url(entry["manifestUrl"], manifest=True)))
    if not isinstance(data.get("folders"), list):
        raise ValueError("Invalid Al Kamel result manifest")
    paths = []
    def walk(nodes):
        for node in nodes:
            if node.get("url"):
                url = _cloud_url(node["url"])
                path = unquote(urlsplit(url).path).removeprefix("/wec/results/")
                if path.startswith(season + "/"):
                    paths.append("Results/" + quote(path, safe="/"))
            walk(node.get("children") or [])
    walk(data["folders"])
    if not paths:
        raise ValueError("Empty Al Kamel result manifest")
    return paths


def _is_cloud_portal(html: str) -> bool:
    return bool(re.search(r"<app-root\b|data-beasties-container", html, re.I))


def _document_url(html: str, href: str) -> str:
    if '<!-- alkamel-cloud -->' in html:
        return _cloud_url("wec/results/" + href.removeprefix("Results/"))
    return f"{BASE}/{href}"


def _fetch(url: str) -> str:
    # The replacement portal does not redirect previously published CSV URLs.
    if url.startswith(BASE + "/Results/"):
        url = _cloud_url("wec/results/" + url.removeprefix(BASE + "/Results/"))
    cache = documents.get()
    if cache is not None and url in cache:
        return cache[url]
    body = fetch_text(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en",
                 "Cache-Control": "no-cache"},
        timeout=20.0,
    )
    if cache is not None:
        cache[url] = body
    return body


def _event_html(season: str, event: str) -> str:
    """Validate file ownership: the portal can serve another event's cache."""
    query = f"season={quote(season)}&evvent={quote(event)}"
    expected = f"Results/{season}/{event}/"
    reverse_query = f"evvent={quote(event)}&season={quote(season)}"
    form_query = urlencode({"season": season, "evvent": event})
    observed: set[str] = set()
    for path, params in (("/", query), ("/index.php", query),
                         ("/", reverse_query), ("/index.php", reverse_query),
                         ("/", form_query), ("/index.php", form_query),
                         ("/index.php", query + "&_refresh=" + uuid4().hex),
                         ("/index.php/", query + "&_refresh=" + uuid4().hex)):
        try:
            html = _fetch(f"{BASE}{path}?{params}")
        except httpx.HTTPError:
            continue
        links = re.findall(r'href="(Results/[^"]+)"', html)
        observed.update("/".join(unquote(link).split("/")[:3]) for link in links)
        if any(unquote(link).startswith(expected) for link in links):
            # Strip links for other seasons/events even on mixed listings.
            return re.sub(
                r'href="(Results/[^"]+)"',
                lambda m: m.group(0) if unquote(m.group(1)).startswith(expected)
                else 'href=""',
                html,
            )
        if _is_cloud_portal(html):
            paths = [p for p in _cloud_paths(season) if unquote(p).startswith(expected)]
            return '<!-- alkamel-cloud -->' + "".join(f'<a href="{escape(p, quote=True)}">file</a>' for p in paths)
        if not links:
            return html  # no published documents yet
    raise ValueError(f"Al Kamel returned files for another event: {season}/{event}; observed={sorted(observed)}")


# ---------------------------------------------------------------------------
# Discovery — season + event params
# ---------------------------------------------------------------------------


def _season_param_for_year(year: int) -> str | None:
    """Our season key is the ending year, not either year of a split season."""
    try:
        html = _fetch(f"{BASE}/")
    except httpx.HTTPError:
        return None
    soup = BeautifulSoup(html, "lxml")
    sel = soup.find("select", {"name": "season"})
    if sel is None:
        if not _is_cloud_portal(html):
            raise ValueError("Al Kamel season selector missing")
        entries = _cloud_seasons()
        options = [(row.get("name", ""), row["id"]) for row in entries]
    else:
        options = [(opt.get_text(strip=True), opt.get("value") or opt.get("Value"))
                   for opt in sel.find_all("option")]
    split = re.compile(rf"{year - 1}\s*[-/–—]\s*(?:{year}|{year % 100:02d})")
    return (next((v for label, v in options if label == str(year) and v), None)
            or next((v for label, v in options if split.fullmatch(label.strip()) and v), None))


def _championship_round(season: str, folder: str) -> int:
    number = int(folder.split("_", 1)[0])
    # Folder 05 was a test, not a round. COTA is round 5 (folder 06);
    # blindly using the prefix assigned three weekends to the next GP.
    if season == "03_2013" and number == 5 and folder.endswith(" TEST"):
        return 0
    if season == "03_2013" and number >= 6:
        return number - 1
    return number


def archive_starts(season: str) -> dict[int, dict[str, str]]:
    """Earliest official session folders, including pre-cloud Le Mans formats.

    A split qualifying session starts with the first group. Do not pick up
    combined classifications, test days, support series or post-race tests.
    """
    starts: dict[int, dict[str, str]] = {}
    for path in _cloud_paths(season):
        parts = unquote(path).split("/")
        if len(parts) < 6 or not re.match(r"^\d{2}_", parts[2]):
            continue
        if not re.fullmatch(r"(?:\d+_)?FIA WEC(?: \([^/]*24 [^/]*MANS\))?|126_24 Heures du Mans",
                            parts[3], re.I):
            continue
        stamp, _, name = parts[4].partition("_")
        if not re.fullmatch(r"\d{12}", stamp):
            continue
        if name == "Race":
            kind = "RACE"
        elif name.startswith("Qualifying") and "after" not in name.lower():
            kind = "Q"
        elif re.fullmatch(r"Free Practice [1-4]", name):
            kind = f"FP{name[-1]}"
        else:
            continue
        weekend = starts.setdefault(_championship_round(season, parts[2]), {})
        if kind == "RACE" and kind in weekend and weekend[kind] != stamp:
            raise ValueError(f"Ambiguous race time: {parts[2]}")
        weekend[kind] = min(weekend.get(kind, stamp), stamp)
    return starts


def fill_archive_starts(event, sessions, weekend):
    """Only backfill missing times for an exact race-date match."""
    if weekend.get("RACE", "")[:8] != event.date_start.strftime("%Y%m%d"):
        return 0
    zone = tz_for_circuit(event.circuit.name)
    if zone == "UTC":
        return 0
    filled = 0
    for session in sessions:
        if session.start_time is None and session.type in weekend:
            session.start_time = _weekend_start(event, weekend[session.type], zone)
            filled += 1
    return filled


def _event_options_for_season(season_param: str) -> list[tuple[int, str]]:
    """Return [(round_num, evvent_param)] for the given season. Round
    is parsed from the leading 'NN_' prefix on each option value."""
    try:
        html = _fetch(f"{BASE}/?season={season_param}")
    except httpx.HTTPError:
        return []
    soup = BeautifulSoup(html, "lxml")
    sel = soup.find("select", {"name": "evvent"})
    if sel is None:
        if not _is_cloud_portal(html):
            raise ValueError("Al Kamel event selector missing")
        names = {unquote(p).split("/")[2] for p in _cloud_paths(season_param)}
        return sorted((_championship_round(season_param, name), name) for name in names
                      if re.match(r"^\d{1,2}_", name))
    out: list[tuple[int, str]] = []
    for opt in sel.find_all("option"):
        value = opt.get("value") or opt.get("Value") or ""
        if re.match(r"^\d{1,2}_", value):
            out.append((_championship_round(season_param, value), value))
    return out


# ---------------------------------------------------------------------------
# Per-event CSV discovery
# ---------------------------------------------------------------------------

# Match Q / Hyperpole / Free-Practice session folders that live under
# the main race-weekend event (`*_FIA WEC`, NOT `_FIA WEC Prologue`
# or support series like `_Legends of Le Mans`). Group 1 is the event
# folder name, 2 is the timestamp, 3 is the session-name body, 4 is the
# optional class qualifier.
_SESSION_FOLDER_RE = re.compile(
    r"Results/[^/]+/[^/]+/(\d+_FIA%20WEC)/(\d{12})_"
    r"(Qualifying|Hyperpole(?:%20[12])?|Free%20Practice%20[1234]|Final%20Practice|Warm%20Up)"
    r"(?:%20(?:-%20)?([A-Za-z0-9-]+))?/",
    re.IGNORECASE,
)


def _name_to_kind(raw: str) -> str | None:
    n = raw.lower()
    if n.startswith("hyperpole"):
        return "HP"
    if n.startswith("qualifying"):
        return "Q"
    if n.startswith("free practice 1"):
        return "FP1"
    if n.startswith("free practice 2"):
        return "FP2"
    if n.startswith("free practice 3") or n.startswith("final practice"):
        return "FP3"
    if n.startswith("free practice 4"):
        return "FP4"
    if n.startswith("warm up"):
        return "WARMUP"
    return None


def _list_session_csvs(
    season_param: str, evvent_param: str
) -> list[tuple[str, str, str, str, str]]:
    """For one event, return [(kind, class_name, classification_url,
    analysis_url, timestamp)] where kind is 'Q', 'HP', 'FP1', 'FP2', or
    'FP3' and timestamp is the 12-char YYYYMMDDHHMM stamp from the
    folder name (circuit-local; convert with the event's tz)."""
    try:
        html = _event_html(season_param, evvent_param)
    except httpx.HTTPError:
        return []
    folders: dict[str, tuple[str, str, str]] = {}
    classifications: dict[str, str] = {}
    analyses: dict[str, str] = {}
    for href in re.findall(r'href="(Results/[^"]+\.CSV)"', html):
        decoded = href.replace("%20", " ")
        slash = decoded.rfind("/")
        if slash < 0:
            continue
        folder = decoded[:slash]
        fname = decoded[slash + 1 :]
        m = _SESSION_FOLDER_RE.search(href + "/")
        if m is None:
            continue
        kind = _name_to_kind(m.group(3).replace("%20", " "))
        if kind is None:
            continue
        cls_name = (m.group(4) or "").upper()
        timestamp = m.group(2)
        folders.setdefault(folder, (kind, cls_name, timestamp))
        if re.match(r"^(03|90)_Classification_", fname, re.IGNORECASE):
            candidate = _document_url(html, href)
            previous = classifications.get(folder)
            if previous is None or classification_priority(candidate) > classification_priority(previous):
                classifications[folder] = candidate
        elif re.match(r"^23_Analysis_", fname, re.IGNORECASE):
            analyses.setdefault(folder, _document_url(html, href))
    out: list[tuple[str, str, str, str, str]] = []
    for folder, (kind, cls_name, timestamp) in folders.items():
        cl = classifications.get(folder)
        if cl is None:
            continue
        an = analyses.get(folder, "")
        out.append((kind, cls_name, cl, an, timestamp))
    return out


def find_weather_url(
    season_param: str, evvent_param: str, kind: str
) -> str | None:
    """Locate one ``26_Weather_*.CSV`` for the requested session kind.
    `kind` is 'RACE', 'Q', 'FP1', 'FP2', 'FP3', 'HP'. For RACE we pick
    the latest published hour so the hot collector advances through changing
    conditions. Returns None if no file exists yet."""
    try:
        html = _event_html(season_param, evvent_param)
    except httpx.HTTPError:
        return None
    race_candidates: list[tuple[int, str]] = []
    for href in re.findall(r'href="(Results/[^"]+\.CSV)"', html):
        decoded = href.replace("%20", " ")
        slash = decoded.rfind("/")
        if slash < 0:
            continue
        fname = decoded[slash + 1 :]
        if not re.match(r"^26_Weather_", fname, re.IGNORECASE):
            continue
        if kind == "RACE":
            race_match = _RACE_HOUR_RE.search(href + "/")
            if race_match is not None:
                race_candidates.append(
                    (int(race_match.group(4)), _document_url(html, href))
                )
            continue
        m = _SESSION_FOLDER_RE.search(href + "/")
        if m is None:
            continue
        folder_kind = _name_to_kind(m.group(3).replace("%20", " "))
        if folder_kind == kind:
            return _document_url(html, href)
    if race_candidates:
        return max(race_candidates, key=lambda item: item[0])[1]
    return None


def _to_float(raw: str) -> float | None:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def parse_weather_summary(text: str) -> dict[str, float | str | None]:
    """Aggregate the weather CSV — median temperatures, max humidity,
    rain flag if any reading > 0. Returns a small dict ready for the
    API layer."""
    rows = _parse_csv(text)
    air: list[float] = []
    track: list[float] = []
    humidity: list[float] = []
    wind: list[float] = []
    rain_seen = False
    for r in rows:
        a = _to_float((r.get("AIR_TEMP") or r.get(" AIR_TEMP") or "").strip())
        t = _to_float((r.get("TRACK_TEMP") or r.get(" TRACK_TEMP") or "").strip())
        h = _to_float((r.get("HUMIDITY") or r.get(" HUMIDITY") or "").strip())
        w = _to_float((r.get("WIND_SPEED") or r.get(" WIND_SPEED") or "").strip())
        rn = _to_float((r.get("RAIN") or r.get(" RAIN") or "").strip())
        if a is not None:
            air.append(a)
        if t is not None:
            track.append(t)
        if h is not None:
            humidity.append(h)
        if w is not None:
            wind.append(w)
        if rn is not None and rn > 0:
            rain_seen = True

    def median(xs: list[float]) -> float | None:
        if not xs:
            return None
        s = sorted(xs)
        return s[len(s) // 2]

    return {
        "air_temp_c": median(air),
        "track_temp_c": median(track),
        "humidity_pct": median(humidity),
        "wind_kph": median(wind),
        "rain": rain_seen,
    }


# Race folders look like `{event}_FIA WEC/{ts}_Race/{NN}_Hour {N}/`. The
# final-hour classification CSV is the official result; the analysis CSV
# next to it covers the whole race.
_RACE_HOUR_RE = re.compile(
    r"Results/[^/]+/[^/]+/(\d+_FIA%20WEC)/(\d{12})_Race/"
    r"(?:(\d{2})_)?Hour%20(\d+)/",
    re.IGNORECASE,
)

# Before 2018 several incompatible classification formats coexist. Only
# consume verified full-race publications with reconciled entry lists.
_LEGACY_RACES = {
    ("03_2013", "07_FUJI SPEED WAY"): "201310201100",
    ("07_2017", "09_BAHRAIN INTERNATIONAL CIRCUIT"): "201711181600",
}


def _list_race_csvs(
    season_param: str, evvent_param: str, known_classification_url: str | None = None,
) -> tuple[str, str, str] | None:
    """Find the final-hour Classification + Analysis CSVs for the race
    weekend's main race. Returns (timestamp, classification_url,
    analysis_url) or None when no race data has been published."""
    try:
        html = _event_html(season_param, evvent_param)
    except httpx.HTTPError:
        return None
    by_hour: dict[int, tuple[str, str, str]] = {}
    classifications: dict[int, str] = {}
    analyses: dict[int, str] = {}
    legacy_stamp = _LEGACY_RACES.get((season_param, evvent_param))
    # The portal can temporarily omit a previously published final-hour file.
    # Revalidate its actual contents instead of falling back to a live hour.
    # Only accept a stored URL owned by this exact official season/event.
    if known_classification_url:
        source = urlsplit(known_classification_url)
        source_path = unquote(source.path)
        if source.netloc == "files.alkamelcloud.com":
            source_path = source_path.replace("/wec/results/", "/Results/", 1)
        match = re.fullmatch(
            re.escape(f"/Results/{season_param}/{evvent_param}/")
            + (rf"\d+_FIA WEC/({legacy_stamp})_Race/Hour (6)/05_" if legacy_stamp else
               r"\d+_FIA WEC/(\d{12})_Race/\d{2}_Hour (\d+)/(?:03|90)_")
            + r"Classification_Race[^/]*\.CSV",
            source_path, re.IGNORECASE,
        )
        if (source.scheme == "https" and source.netloc in (urlsplit(BASE).netloc, "files.alkamelcloud.com")
                and not source.query and not source.fragment and match):
            hour = int(match.group(2))
            classifications[hour] = (_cloud_url("wec/results/" + source_path.removeprefix("/Results/"))
                                     if '<!-- alkamel-cloud -->' in html else known_classification_url)
            by_hour[hour] = (match.group(1), "", "")
    for href in re.findall(r'href="(Results/[^"]+\.CSV)"', html):
        decoded = href.replace("%20", " ")
        slash = decoded.rfind("/")
        if slash < 0:
            continue
        fname = decoded[slash + 1 :]
        m = _RACE_HOUR_RE.search(href + "/")
        if m is None:
            continue
        hour = int(m.group(4))
        timestamp = m.group(2)
        legacy = m.group(3) is None
        if legacy and (timestamp != legacy_stamp or hour != 6):
            continue
        by_hour.setdefault(hour, (timestamp, "", ""))
        if re.match(r"^05_Classification_Race" if legacy else r"^(03|90)_Classification_Race",
                    fname, re.IGNORECASE):
            candidate = _document_url(html, href)
            previous = classifications.get(hour)
            # Prefer an explicitly amended/final document over a provisional
            # sibling regardless of the order of links in the listing.
            if previous is None or classification_priority(candidate) > classification_priority(previous):
                classifications[hour] = candidate
        elif not legacy and re.match(r"^23_Analysis_Race", fname, re.IGNORECASE):
            analyses[hour] = _document_url(html, href)
    if not classifications:
        return None
    # A new hour's weather/analysis can appear before its classification.
    # Keep serving the latest published classification in that interval.
    last_hour = max(classifications)
    cl = classifications.get(last_hour)
    if cl is None:
        return None
    an = analyses.get(last_hour, "")
    timestamp = by_hour[last_hour][0]
    return timestamp, cl, an


def classification_priority(url: str) -> tuple[int, int, str]:
    decoded = unquote(url).casefold()
    amended = bool(re.search(r"amended|revised", decoded))
    final = bool(re.search(r"[_ /]final(?:\.|_)", decoded))
    revision = re.search(r"(?:amended|revised|final)[_ -]*(\d+)", decoded)
    return (2 if amended else 1 if final else 0,
            int(revision.group(1)) if revision else 0, decoded)


def race_result_status(url: str, event_name: str) -> str:
    """Final means explicitly final; a full-duration snapshot is completed.

    Do not infer completion merely because the scheduled finish has passed:
    red flags can extend a race, and the last available file may be mid-race.
    """
    if re.search(r"[_ /](?:Final|Amended|Revised)(?:\.|_|[ -]\d)", unquote(url), re.IGNORECASE):
        return "final"
    from app.ingest.scheduled import _race_duration
    match = _RACE_HOUR_RE.search(url.replace("/wec/results/", "/Results/"))
    if match and int(match.group(4)) >= _race_duration(event_name).total_seconds() / 3600:
        return "completed"
    return "live"


# ---------------------------------------------------------------------------
# CSV parsers
# ---------------------------------------------------------------------------


def _parse_csv(text: str) -> list[dict[str, str]]:
    """Al Kamel CSVs are semicolon-separated with a UTF-8 BOM. Whitespace
    around field names is inconsistent (some headers have a leading
    space), so we strip header keys."""
    text = text.lstrip("﻿")
    if re.match(r"\s*<(?:!doctype|html|head)\b", text, re.I):
        raise ValueError("Al Kamel returned HTML instead of timing CSV")
    reader = csv.reader(io.StringIO(text), delimiter=";")
    rows = list(reader)
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    out: list[dict[str, str]] = []
    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        record: dict[str, str] = {}
        for i, key in enumerate(header):
            record[key] = row[i].strip() if i < len(row) else ""
        out.append(record)
    return out


def _parse_classification(text: str) -> dict[str, str]:
    """Map car number → official best lap time (e.g. '1:30.127')."""
    out: dict[str, str] = {}
    for r in _parse_csv(text):
        num = r.get("NUMBER") or r.get(" NUMBER")
        time = r.get("TIME") or r.get(" TIME")
        if num and time and time != "":
            out[num.strip()] = time.strip()
    return out


def _parse_classification_full(text: str) -> list[dict[str, str]]:
    """Full-field classification parse for practice. Returns ordered
    rows with position, car number, class, team, time, gap, laps,
    kph."""
    out: list[dict[str, str]] = []
    for r in _parse_csv(text):
        num = (r.get("NUMBER") or r.get(" NUMBER") or "").strip()
        if not num:
            continue
        out.append(
            {
                "position": (r.get("POS") or "").strip(),
                "number": num,
                "class": (r.get("CLASS") or "").strip(),
                "team": (r.get("TEAM") or "").strip(),
                "time": (r.get("TIME") or r.get(" TIME") or "").strip(),
                "gap": (
                    r.get("GAP_FIRST") or r.get(" GAP_FIRST") or ""
                ).strip(),
                "laps": (r.get(" LAPS") or r.get("LAPS") or "").strip(),
                "kph": (r.get("KPH") or r.get(" KPH") or "").strip(),
            }
        )
    return out


def _hms_to_ms(raw: str) -> int | None:
    """Parse `[H:]M:SS.xxx` cumulative time strings to milliseconds."""
    if not raw:
        return None
    parts = raw.split(":")
    try:
        if len(parts) == 3:
            h = int(parts[0])
            m = int(parts[1])
            s = float(parts[2])
        elif len(parts) == 2:
            h = 0
            m = int(parts[0])
            s = float(parts[1])
        else:
            return None
    except ValueError:
        return None
    return int(round(((h * 60 + m) * 60 + s) * 1000))


def _parse_lap_analysis(text: str) -> list[dict[str, str]]:
    """Lightweight parse of the race analysis CSV — one dict per lap
    with the fields we care about (NUMBER, LAP_NUMBER, LAP_TIME,
    ELAPSED, CLASS, TEAM, DRIVER_NAME, KPH, CROSSING_FINISH_LINE_IN_PIT,
    PIT_TIME, TOP_SPEED, S1/S2/S3)."""
    out: list[dict[str, str]] = []
    for r in _parse_csv(text):
        num = (r.get("NUMBER") or r.get(" NUMBER") or "").strip()
        lap = (r.get("LAP_NUMBER") or r.get(" LAP_NUMBER") or "").strip()
        if not num or not lap:
            continue
        out.append(
            {
                "number": num,
                "lap": lap,
                "lap_time": _normalize_lap_time(
                    (r.get("LAP_TIME") or r.get(" LAP_TIME") or "").strip()
                ),
                "elapsed": (r.get("ELAPSED") or r.get(" ELAPSED") or "").strip(),
                "class": (r.get("CLASS") or "").strip(),
                "team": (r.get("TEAM") or "").strip(),
                "driver": (r.get("DRIVER_NAME") or r.get(" DRIVER_NAME") or "").strip(),
                "kph": (r.get("KPH") or r.get(" KPH") or "").strip(),
                "in_pit": (
                    r.get("CROSSING_FINISH_LINE_IN_PIT")
                    or r.get(" CROSSING_FINISH_LINE_IN_PIT")
                    or ""
                ).strip(),
                "pit_time": (r.get("PIT_TIME") or r.get(" PIT_TIME") or "").strip(),
                "top_speed": (
                    r.get("TOP_SPEED") or r.get(" TOP_SPEED") or ""
                ).strip(),
                "s1": (r.get("S1") or r.get(" S1") or "").strip(),
                "s2": (r.get("S2") or r.get(" S2") or "").strip(),
                "s3": (r.get("S3") or r.get(" S3") or "").strip(),
            }
        )
    return out


def fetch_race_lap_data(
    season_param: str, evvent_param: str
) -> list[dict[str, str]]:
    """Convenience wrapper for the API layer: discover the race analysis
    CSV for an event and return parsed lap rows. Empty list when the
    race hasn't been published yet."""
    csvs = _list_race_csvs(season_param, evvent_param)
    if csvs is None:
        return []
    _ts, _cl, analysis_url = csvs
    if not analysis_url:
        return []
    try:
        return _parse_lap_analysis(_fetch(analysis_url))
    except httpx.HTTPError:
        return []


def resolve_event_params(
    year: int, round_num: int
) -> tuple[str, str] | None:
    """Translate (season year, round number) into the (season_param,
    evvent_param) URL slugs Al Kamel expects. None when the season or
    round can't be resolved on the upstream listing page."""
    season_param = _season_param_for_year(year)
    if season_param is None:
        return None
    options = _event_options_for_season(season_param)
    evvent_param = next((ev for r, ev in options if r == round_num), None)
    if evvent_param is None:
        return None
    return season_param, evvent_param


def fetch_qualifying_sectors(
    season_param: str, evvent_param: str
) -> dict[str, tuple[str, str, str]]:
    """For one race weekend, walk every Q + Hyperpole analysis CSV and
    return {car_number: (s1, s2, s3)} for each car's fastest Q lap.
    Hyperpole overrides Q when both ran. Empty dict when no Q/HP CSV
    has been published yet."""
    out_q: dict[str, tuple[str, str, str]] = {}
    out_hp: dict[str, tuple[str, str, str]] = {}
    for kind, _cls, _cl_url, an_url, _ts in _list_session_csvs(
        season_param, evvent_param
    ):
        if kind not in ("Q", "HP") or not an_url:
            continue
        try:
            laps = _parse_lap_analysis(_fetch(an_url))
        except httpx.HTTPError:
            continue
        # Per car: lap with the smallest LAP_TIME wins.
        best_by_car: dict[str, tuple[int, str, str, str]] = {}
        for r in laps:
            lt_ms = _hms_to_ms(r.get("lap_time") or "")
            if lt_ms is None or lt_ms <= 0:
                continue
            s1 = r.get("s1") or ""
            s2 = r.get("s2") or ""
            s3 = r.get("s3") or ""
            if not (s1 and s2 and s3):
                continue
            num = r["number"]
            cur = best_by_car.get(num)
            if cur is None or lt_ms < cur[0]:
                best_by_car[num] = (lt_ms, s1, s2, s3)
        bucket = out_hp if kind == "HP" else out_q
        for num, (_lt, s1, s2, s3) in best_by_car.items():
            bucket[num] = (s1, s2, s3)
    return {**out_q, **out_hp}  # HP wins when both present


def fetch_session_weather(
    season_param: str, evvent_param: str, session_kind: str
) -> dict[str, float | str | None] | None:
    """One-shot weather summary for a session — locates the relevant
    26_Weather CSV, parses, returns the aggregated dict. None when the
    CSV hasn't been published or the fetch fails."""
    url = find_weather_url(season_param, evvent_param, session_kind)
    if url is None:
        return None
    try:
        return parse_weather_summary(_fetch(url))
    except httpx.HTTPError:
        return None


def _normalize_lap_time(raw: str) -> str:
    """Race CSVs format laps like `1'32.625` (single-quote separator);
    timed sessions use `1:32.625`. Normalize to the colon form so the
    rest of the system stays uniform."""
    return raw.replace("'", ":")


def _parse_race_classification(text: str) -> list[dict[str, str]]:
    """Race classifications use a different schema than the timed
    sessions: POSITION/NUMBER/STATUS/LAPS/GAP_FIRST/FL_TIME etc."""
    out: list[dict[str, str]] = []
    for r in _parse_csv(text):
        num = (r.get("NUMBER") or r.get(" NUMBER") or "").strip()
        if not num:
            continue
        out.append(
            {
                "position": (r.get("POSITION") or "").strip(),
                "number": num,
                "class": (r.get("CLASS") or "").strip(),
                "team": (r.get("TEAM") or "").strip(),
                "status": (r.get("STATUS") or "").strip(),
                "drivers": " / ".join(r[f"DRIVER_{i}"].strip() for i in range(1, 6) if r.get(f"DRIVER_{i}", "").strip()),
                "laps": (r.get("LAPS") or r.get(" LAPS") or "").strip(),
                "gap": (
                    r.get("GAP_FIRST") or r.get(" GAP_FIRST") or ""
                ).strip(),
                "best_lap": _normalize_lap_time(
                    (r.get("FL_TIME") or r.get(" FL_TIME") or "").strip()
                ),
            }
        )
    return out


def _apply_race_classification(
    row: models.SessionResult,
    data: dict[str, str],
    *,
    pit_stops: int | None,
    top_speed_kph: float | None,
) -> bool:
    """Apply the latest published race-hour snapshot to an existing row.

    Al Kamel publishes a new classification throughout the race. Position and
    gap therefore need the same overwrite semantics as laps and status; only
    updating telemetry fields would leave the dashboard frozen at the first
    classification seen by the collector.
    """
    changed = False
    if data.get("drivers") and row.drivers != data["drivers"]:
        row.drivers = data["drivers"]
        changed = True
    try:
        position = int(data["position"])
    except (KeyError, ValueError):
        position = None
    if not is_classified(data.get("status")):
        position = 0
    if position is not None and row.position != position:
        row.position = position
        changed = True

    gap = data.get("gap") or None
    if row.gap != gap:
        row.gap = gap
        changed = True

    best_lap = data.get("best_lap")
    if best_lap and row.best_lap != best_lap:
        row.best_lap = best_lap
        changed = True

    status = data.get("status") or None
    if row.status != status:
        row.status = status
        changed = True

    laps = data.get("laps")
    if laps:
        try:
            lap_count = int(laps)
        except ValueError:
            pass
        else:
            if row.laps != lap_count:
                row.laps = lap_count
                changed = True

    if pit_stops is not None and row.pit_stops != pit_stops:
        row.pit_stops = pit_stops
        changed = True
    if top_speed_kph is not None and row.top_speed_kph != top_speed_kph:
        row.top_speed_kph = top_speed_kph
        changed = True
    return changed


def _parse_pit_events(text: str) -> list[dict]:
    """One dict per pit visit: {'number', 'lap', 'duration_ms'}.
    Race lap 1 (rolling start) has no PIT_TIME so isn't picked up — each
    row corresponds to a real stop."""
    out: list[dict] = []
    for r in _parse_csv(text):
        num = (r.get("NUMBER") or r.get(" NUMBER") or "").strip()
        if not num:
            continue
        pit = (r.get("PIT_TIME") or r.get(" PIT_TIME") or "").strip()
        if not pit:
            continue
        lap = (r.get("LAP_NUMBER") or r.get(" LAP_NUMBER") or "").strip()
        try:
            lap_num = int(lap)
        except ValueError:
            continue
        out.append(
            {
                "number": num,
                "lap": lap_num,
                "duration_ms": _hms_to_ms(pit),
            }
        )
    return out


def _parse_pit_counts(text: str) -> dict[str, int]:
    """Backwards-compatible counts derived from `_parse_pit_events`."""
    counts: dict[str, int] = {}
    for ev in _parse_pit_events(text):
        counts[ev["number"]] = counts.get(ev["number"], 0) + 1
    return counts


def _normalize_class(raw: str) -> str | None:
    """Map Al Kamel's CLASS column to our canonical class keys."""
    s = raw.strip().upper().replace(".", "").replace(" ", "").replace("-", "")
    if s in {"HYPERCAR", "LMH", "LMDH"}:
        return "HYPERCAR"
    if s in {"GT3", "LMGT3"}:
        return "LMGT3"
    if s in {"LMP1", "LMP1H", "LMP1L"}:
        return "LMP1"
    if s == "LMP2":
        return "LMP2"
    if s in {"LMGTEPRO", "GTEPRO"}:
        return "LMGTE_PRO"
    if s in {"LMGTEAM", "GTEAM"}:
        return "LMGTE_AM"
    return None


def _parse_analysis_drivers(text: str) -> dict[str, list[tuple[str, str]]]:
    """Map car number → ordered list of (lap_time, driver_name) tuples.

    Multiple drivers may appear if the team rotated runners; we keep
    every lap so a later .get() can pick the one matching the official
    best time."""
    out: dict[str, list[tuple[str, str]]] = {}
    for r in _parse_csv(text):
        num = r.get("NUMBER") or r.get(" NUMBER")
        if not num:
            continue
        lap = r.get("LAP_TIME") or r.get(" LAP_TIME")
        driver = r.get("DRIVER_NAME") or r.get(" DRIVER_NAME")
        if not lap or not driver:
            continue
        out.setdefault(num.strip(), []).append((lap.strip(), driver.strip()))
    return out


def _format_driver_name(raw: str) -> str:
    """Al Kamel stores names as 'First LASTNAME' — the surname is upper
    case and separated by a space. Title-case the surname so display
    matches our other sources ('Sébastien BUEMI' → 'Sébastien Buemi')."""
    # The 2013 Fuji practice analysis misspells the name on the entry list.
    if raw.strip().casefold() == "tsuigio matsuda":
        return "Tsugio Matsuda"
    parts = raw.split()
    if not parts:
        return raw
    fixed = []
    for p in parts:
        if p.isupper() and len(p) > 1:
            # Preserve hyphenated all-caps surnames ("PIER GUIDI" stays;
            # last token still title-cased).
            fixed.append(p.title())
        else:
            fixed.append(p)
    return " ".join(fixed)


# ---------------------------------------------------------------------------
# Driver-per-car resolver
# ---------------------------------------------------------------------------


def _drivers_for_session(
    classification: dict[str, str],
    analysis: dict[str, list[tuple[str, str]]],
) -> dict[str, str]:
    """For each classified car, find the driver who set the official
    best lap. If the analysis CSV is missing, fall back to nothing."""
    out: dict[str, str] = {}
    for car_no, best in classification.items():
        laps = analysis.get(car_no)
        if not laps:
            continue
        # Direct hit on the formatted lap time.
        match = next((d for (t, d) in laps if t == best), None)
        if match is None:
            # Some sessions store the best lap in classification with
            # extra zero padding ('1:30.127' vs '01:30.127'); normalize.
            norm_best = best.lstrip("0")
            match = next(
                (d for (t, d) in laps if t.lstrip("0") == norm_best),
                None,
            )
        if match is None:
            # Last resort: who set the fastest lap of any kind in this
            # session. Works for hyperpole sessions where only one
            # driver runs, even if our time string can't be matched
            # due to formatting glitches.
            best_pair = min(
                ((t, d) for (t, d) in laps if t),
                key=lambda kv: _lap_to_ms(kv[0]) or 10**9,
                default=None,
            )
            match = best_pair[1] if best_pair else None
        if match:
            out[car_no] = _format_driver_name(match)
    return out


def _lap_to_ms(lap: str) -> int | None:
    m = re.match(r"^(\d+):([0-5]\d)(?:\.(\d{1,3}))?$", lap)
    if not m:
        return None
    return int(m.group(1)) * 60_000 + int(m.group(2)) * 1_000 + int((m.group(3) or "").ljust(3, "0"))


# ---------------------------------------------------------------------------
# Enrichment entry-point
# ---------------------------------------------------------------------------


def enrich_qualifying_drivers(
    db: Session,
    season_id: int,
    year: int,
    *,
    event_id: int | None = None,
) -> int:
    """For every Q SessionResult in the given season, look up the Al
    Kamel timing folder. Creates the Q Session row and per-car
    SessionResult rows when Wikipedia hasn't published the qualifying
    table yet (e.g. the day after a race), and stamps qualifying_lap
    / hyperpole_lap / qualifying_driver / hyperpole_driver onto each
    row. Returns the number of rows touched."""
    season_param = _season_param_for_year(year)
    if season_param is None:
        return 0
    events = _event_options_for_season(season_param)
    if not events:
        return 0
    by_round: dict[int, str] = {r: ev for r, ev in events}

    event_query = db.query(models.Event).filter(
        models.Event.season_id == season_id
    )
    if event_id is not None:
        event_query = event_query.filter(models.Event.id == event_id)
    db_events = event_query.all()
    updated = 0
    for ev in db_events:
        evvent_param = by_round.get(ev.round)
        if evvent_param is None:
            continue

        # Walk every Q + HP CSV per class. We need the listing once
        # to know whether to spin up a Q Session row before any rows
        # land, so collect first.
        csvs = [
            entry
            for entry in _list_session_csvs(season_param, evvent_param)
            if entry[0] in ("Q", "HP")
        ]
        if not csvs:
            continue

        # Reuse season-wide Car list so we can resolve cars that have
        # no SessionResult yet (post-race-only winners case).
        season_cars = (
            db.query(models.Car)
            .options(joinedload(models.Car.race_class))
            .filter(models.Car.season_id == season_id)
            .all()
        )
        if not season_cars:
            continue
        car_by_number = {c.number: c for c in season_cars}

        # Ensure the Q Session row exists. Use the earliest Q
        # timestamp from Al Kamel as start_time; HP slots in later
        # but folds into the same Session in our schema.
        q_session = (
            db.query(models.Session)
            .filter(
                models.Session.event_id == ev.id,
                models.Session.type == "Q",
            )
            .first()
        )
        circuit_tz = (
            tz_for_circuit(ev.circuit.name) if ev.circuit else None
        )
        q_timestamps = [ts for kind, _cls, _cl, _an, ts in csvs if kind == "Q"]
        stamp = min(q_timestamps) if q_timestamps else csvs[0][4]
        if q_session is None:
            q_session = models.Session(
                event_id=ev.id,
                type="Q",
                start_time=_timestamp_to_utc(stamp, circuit_tz),
            )
            db.add(q_session)
            db.flush()
        # An official timing publication supersedes a previously cancelled state.
        if q_session.result_status == "cancelled":
            q_session.result_status = None

        results = (
            db.query(models.SessionResult)
            .options(joinedload(models.SessionResult.car))
            .filter(models.SessionResult.session_id == q_session.id)
            .all()
        )
        by_car_number = {r.car.number: r for r in results}
        official_grid: dict[str, dict[str, str]] = {}
        hp_stage: dict[str, str] = {}
        loaded = []
        # Fetch all classifications before replacing stale qualifying fields.
        # A partial fetch must not erase the last known classification.
        for entry in sorted(csvs, key=lambda x: x[4]):
            document = _fetch(entry[2])
            records = _parse_csv(document)
            if (not records or "TIME" not in records[0]
                    or not any(record.get("NUMBER") for record in records)):
                raise ValueError(f"Empty qualifying classification: {entry[2]}")
            loaded.append((entry, document))
        # Published timing folders capture the actual session start, including
        # delays and split-class sessions absent from the advance timetable.
        q_session.start_time = _weekend_start(ev, stamp, circuit_tz)
        for row in results:
            if by_car_number[row.car.number] is not row:
                # Some source tables repeat a car (e.g. amended grids).
                # Keep one result per car so class positions stay correct.
                db.delete(row)
                updated += 1
                continue
            if any(value is not None for value in (
                row.qualifying_lap, row.hyperpole_lap, row.best_lap,
                row.qualifying_driver, row.hyperpole_driver,
                row.s1_time, row.s2_time, row.s3_time,
            )):
                updated += 1
            row.qualifying_lap = row.hyperpole_lap = row.best_lap = None
            row.qualifying_driver = row.hyperpole_driver = None
            row.s1_time = row.s2_time = row.s3_time = None

        for (kind, _cls, classification_url, analysis_url, _ts), cl_csv in loaded:
            records = _parse_csv(cl_csv)
            # Classification membership does not require a valid lap. Cars
            # with deleted laps or no running still belong on the official
            # grid; keep their times null rather than dropping their rows.
            for record in records:
                car_no = record.get("NUMBER")
                if kind == "HP" and car_no:
                    hp_stage[car_no] = _ts
                if not car_no or car_no in by_car_number:
                    continue
                car = car_by_number.get(car_no)
                if car is None:
                    continue
                row = models.SessionResult(
                    session_id=q_session.id, car_id=car.id, car=car, position=0,
                )
                db.add(row)
                by_car_number[car_no] = row
                updated += 1
            if records and "QP_HC" in records[0]:
                # Combined classification is the official grid, not another
                # Q1 session. TIME is the grid-deciding lap, not the Q1 lap.
                official_grid = {r["NUMBER"]: r for r in records if r.get("NUMBER")}
                continue
            classification = _parse_classification(cl_csv)
            if not classification:
                continue
            analysis: dict[str, list[tuple[str, str]]] = {}
            # Sectors of each car's best lap — same source CSV as the
            # driver attribution, computed inline so we only fetch
            # once. Stored to DB so the API doesn't need to refetch.
            sectors_by_car: dict[str, tuple[str, str, str]] = {}
            if analysis_url:
                try:
                    analysis_text = _fetch(analysis_url)
                except httpx.HTTPError:
                    if db.info.get("require_official_timing"):
                        raise
                    analysis_text = ""
                if analysis_text:
                    analysis = _parse_analysis_drivers(analysis_text)
                    best_ms_by_car: dict[str, int] = {}
                    for lap in _parse_lap_analysis(analysis_text):
                        lt_ms = _hms_to_ms(lap.get("lap_time") or "")
                        if lt_ms is None or lt_ms <= 0:
                            continue
                        s1 = lap.get("s1") or ""
                        s2 = lap.get("s2") or ""
                        s3 = lap.get("s3") or ""
                        if not (s1 and s2 and s3):
                            continue
                        num = lap["number"]
                        if lt_ms != _hms_to_ms(classification.get(num, "")):
                            continue  # exclude deleted laps from sector data
                        if num not in best_ms_by_car or lt_ms < best_ms_by_car[num]:
                            best_ms_by_car[num] = lt_ms
                            sectors_by_car[num] = (s1, s2, s3)
            drivers = _drivers_for_session(classification, analysis)
            lap_field = "hyperpole_lap" if kind == "HP" else "qualifying_lap"
            drv_field = "hyperpole_driver" if kind == "HP" else "qualifying_driver"

            for car_no, lap_time in classification.items():
                row = by_car_number.get(car_no)
                if row is None:
                    continue
                changed = False
                normalized = _normalize_lap_time(lap_time)
                if normalized and getattr(row, lap_field) != normalized:
                    setattr(row, lap_field, normalized)
                    changed = True
                preferred = (
                    row.hyperpole_lap or row.qualifying_lap or normalized
                )
                if preferred and row.best_lap != preferred:
                    row.best_lap = preferred
                    changed = True
                drv_name = drivers.get(car_no)
                if drv_name and getattr(row, drv_field) != drv_name:
                    setattr(row, drv_field, drv_name)
                    changed = True
                # HP sectors override Q sectors (same precedence as
                # best_lap above).
                triple = sectors_by_car.get(car_no)
                if triple is not None and (kind == "HP" or not row.hyperpole_lap):
                    s1, s2, s3 = triple
                    if row.s1_time != s1 or row.s2_time != s2 or row.s3_time != s3:
                        row.s1_time = s1
                        row.s2_time = s2
                        row.s3_time = s3
                        changed = True
                if changed:
                    updated += 1

        for number, data in official_grid.items():
            row = by_car_number.get(number)
            if row is None:
                continue
            q = data.get("QP_HC") or data.get("QP_LMGT3") or ""
            hp = data.get("HP_HC") or data.get("HP_LMGT3") or ""
            row.qualifying_lap = _normalize_lap_time(q) or None
            row.hyperpole_lap = _normalize_lap_time(hp) or None
            row.best_lap = _normalize_lap_time(data.get("TIME") or hp or q) or None
            if not hp:
                row.hyperpole_driver = None
            updated += 1

        # Prefer the published classification. Without a combined file (Le
        # Mans), keep classes together and rank HP2 ahead of HP1 ahead of Q.
        class_order = {"HYPERCAR": 0, "LMP1": 0, "LMP2": 1,
                       "LMGTE_PRO": 2, "LMGT3": 3, "LMGTE_AM": 3}
        ranked = sorted(
            by_car_number.values(),
            key=lambda r: (
                (0, int(official_grid[r.car.number]["POSITION"]), 0, 0)
                if r.car.number in official_grid
                and official_grid[r.car.number].get("POSITION", "").isdigit()
                else (1, class_order.get(r.car.race_class.name, 9),
                      -int(hp_stage.get(r.car.number, "0")),
                      _lap_to_ms(r.best_lap or "") or 10**12)
            ),
        )
        for i, r in enumerate(ranked, start=1):
            if r.position != i:
                r.position = i
                updated += 1
    if updated:
        db.commit()
    return updated


def ingest_practice_results(
    db: Session,
    season_id: int,
    year: int,
    *,
    event_id: int | None = None,
    session_types: set[str] | None = None,
) -> int:
    """Update each Free Practice session's SessionResult rows in place with the
    full Al Kamel classification (vs. the class-fastest-only set we get
    from Wikipedia). Returns total rows inserted across all sessions."""
    season_param = _season_param_for_year(year)
    if season_param is None:
        return 0
    events = _event_options_for_season(season_param)
    if not events:
        return 0
    by_round: dict[int, str] = {r: ev for r, ev in events}

    inserted_total = 0
    event_query = (
        db.query(models.Event)
        .options(joinedload(models.Event.circuit))
        .filter(models.Event.season_id == season_id)
    )
    if event_id is not None:
        event_query = event_query.filter(models.Event.id == event_id)
    for ev in event_query.all():
        evvent_param = by_round.get(ev.round)
        if evvent_param is None:
            continue
        sessions_by_kind: dict[str, models.Session] = {
            s.type: s
            for s in db.query(models.Session)
            .filter(
                models.Session.event_id == ev.id,
                models.Session.type.in_(["FP1", "FP2", "FP3", "FP4", "WARMUP"]),
            )
            .all()
        }
        cars = (
            db.query(models.Car)
            .filter(models.Car.season_id == season_id)
            .all()
        )
        if not cars:
            # No entry list for this season — practice rows would have
            # nothing to attach to.
            continue
        cars_by_key = {(c.number, c.race_class_id): c for c in cars}
        cars_by_number: dict[str, models.Car] = {}
        for c in cars:
            cars_by_number.setdefault(c.number, c)

        race_class_ids: dict[str, int] = {
            rc.name: rc.id for rc in db.query(models.RaceClass).all()
        }
        circuit_tz = (
            tz_for_circuit(ev.circuit.name) if ev.circuit else None
        )

        csvs = _list_session_csvs(season_param, evvent_param)
        grouped = {}
        for entry in csvs:
            grouped.setdefault(entry[0], []).append(entry)
        for kind, entries in grouped.items():
            if kind not in ("FP1", "FP2", "FP3", "FP4", "WARMUP") or (
                session_types is not None and kind not in session_types
            ):
                continue
            for entry in entries:
                _weekend_start(ev, entry[4], circuit_tz)
            rows, analysis, timestamp = _practice_snapshot(entries)
            classification_url = ", ".join(entry[2] for entry in entries)
            session = sessions_by_kind.get(kind)
            if session is None:
                # Older Wikipedia pages didn't have practice tables, so
                # we never created the session. Spin it up now from the
                # Al Kamel folder timestamp.
                session = models.Session(
                    event_id=ev.id,
                    type=kind,
                    start_time=_timestamp_to_utc(timestamp, circuit_tz),
                )
                db.add(session)
                db.flush()
                sessions_by_kind[kind] = session
            if not rows:
                if db.info.get("require_official_timing"):
                    raise ValueError(f"Empty practice classification: {classification_url}")
                continue
            session.start_time = _timestamp_to_utc(timestamp, circuit_tz)
            classification = {r["number"]: r["time"] for r in rows if r["time"]}
            best_lap_drivers = _drivers_for_session(classification, analysis)

            existing = db.query(models.SessionResult).filter_by(session_id=session.id).all()
            by_car = {row.car_id: row for row in existing}
            incoming = {}
            for i, r in enumerate(rows):
                cls_key = _normalize_class(r["class"])
                car: models.Car | None = None
                if cls_key and cls_key in race_class_ids:
                    car = cars_by_key.get(
                        (r["number"], race_class_ids[cls_key])
                    )
                if car is None:
                    car = cars_by_number.get(r["number"])
                if car is None:
                    # Le Mans includes guest entries outside our season roster.
                    # Validate coverage of owned rows, not unrelated entries.
                    continue
                if car.id in incoming:
                    raise ValueError(f"Duplicate practice car #{r['number']}: {classification_url}")
                pos: int
                try:
                    pos = int(r["position"])
                except ValueError:
                    pos = i + 1
                laps_int: int | None
                try:
                    laps_int = int(r["laps"]) if r["laps"] else None
                except ValueError:
                    laps_int = None
                incoming[car.id] = dict(
                    position=pos, best_lap=r["time"] or None,
                    gap=r["gap"] or None, laps=laps_int,
                    drivers=best_lap_drivers.get(r["number"]) or None,
                )
            if not set(by_car).issubset(incoming):
                raise ValueError(f"Practice coverage decreased: {classification_url}")
            for car_id, values in incoming.items():
                row = by_car.get(car_id)
                if row is None:
                    row = models.SessionResult(session_id=session.id, car_id=car_id, **values)
                    db.add(row)
                else:
                    for field, value in values.items():
                        setattr(row, field, value)
                inserted_total += 1
            for row in existing:
                if by_car[row.car_id] is not row:
                    db.delete(row)
            db.commit()
    return inserted_total


def _practice_snapshot(entries):
    """Merge split-class publications before validating or replacing a session."""
    rows = []
    analysis = {}
    numbers = set()
    for _kind, _cls, classification_url, analysis_url, _timestamp in entries:
        part = _parse_classification_full(_fetch(classification_url))
        if not part:
            raise ValueError(f"Empty practice classification: {classification_url}")
        for row in part:
            if row["number"] in numbers:
                raise ValueError(f"Duplicate practice car #{row['number']}: {classification_url}")
            numbers.add(row["number"])
        rows.extend(part)
        if analysis_url:
            analysis.update(_parse_analysis_drivers(_fetch(analysis_url)))
    if len(entries) > 1:
        rows.sort(key=lambda row: (_lap_to_ms(row["time"]) or 10**12, row["number"]))
        for i, row in enumerate(rows, 1):
            row["position"] = str(i)
    return rows, analysis, min(entry[4] for entry in entries)


def enrich_seasons(db: Session, years: Iterable[int]) -> dict[int, int]:
    """Run enrich_qualifying_drivers for several years; returns
    {year: rows_updated}. Skips years with no matching season row."""
    out: dict[int, int] = {}
    for y in years:
        season = (
            db.query(models.Season).filter(models.Season.year == y).first()
        )
        if season is None:
            continue
        out[y] = enrich_qualifying_drivers(db, season.id, y)
    return out


def ingest_practice_seasons(
    db: Session, years: Iterable[int]
) -> dict[int, int]:
    """Bulk practice ingest helper — {year: rows_inserted}."""
    out: dict[int, int] = {}
    for y in years:
        season = (
            db.query(models.Season).filter(models.Season.year == y).first()
        )
        if season is None:
            continue
        out[y] = ingest_practice_results(db, season.id, y)
    return out


def canonical_race_lineup(raw: str, candidates: list[models.Driver]) -> str:
    """Keep published membership/order while resolving known roster spellings.

    A uniquely matching surname within the same car resolves Philip/Phil and
    Daniel/Dan aliases. Ambiguous/new names stay visible in their source form.
    """
    from app.ingest.fiawec_standings import _normalize_name
    names = []
    for source_name in (name.strip() for name in raw.split("/") if name.strip()):
        tokens = set(_normalize_name(source_name).split())
        exact = [driver for driver in candidates if set(_normalize_name(driver.name).split()) == tokens]
        matches = exact or [driver for driver in candidates if _normalize_name(driver.name).split()[-1:] and
                           _normalize_name(driver.name).split()[-1] in tokens]
        names.append(matches[0].name if len(matches) == 1 else _format_driver_name(source_name))
    return " / ".join(dict.fromkeys(names))


def validate_race_snapshot(session, existing, incoming, status, source_url, cars, *, allow_guest_entries=False):
    """Reject partial/stale published snapshots before mutating good timing.

    A new explicit final classification may legitimately correct lap counts.
    Never infer that an older live file supersedes a completed/final result.
    """
    numbers = [row["number"] for row in incoming]
    if len(numbers) != len(set(numbers)):
        raise ValueError(f"Duplicate race cars: {source_url}")
    tracked_classes = {car.race_class.name for car in cars.values()}
    positions: set[int] = set()
    for row in incoming:
        source_class = _normalize_class(row.get("class", ""))
        car = cars.get(row["number"])
        # Le Mans admits identified guest entries in season classes too.
        # Elsewhere only a known, entirely untracked class may be omitted.
        identified_guest = allow_guest_entries and source_class and row.get("team") and row.get("drivers")
        if car is None and not identified_guest and (source_class is None or source_class in tracked_classes):
            raise ValueError(f"Unknown race car {row['number']}: {source_url}")
        if car is not None and source_class is not None and source_class != car.race_class.name:
            raise ValueError(f"Race car class mismatch {row['number']}: {source_url}")
        if "position" in row and is_classified(row.get("status")):
            if not row["position"].isdigit() or int(row["position"]) < 1:
                raise ValueError(f"Invalid classified position: {source_url}")
            position = int(row["position"])
            if position in positions:
                raise ValueError(f"Duplicate classified position: {source_url}")
            positions.add(position)
    if {row.car.number for row in existing} - set(numbers):
        raise ValueError(f"Race coverage decreased: {source_url}")
    states = {None: 0, "live": 1, "completed": 2, "final": 3}
    if states.get(session.result_status, 0) > states[status]:
        raise ValueError(f"Race state regressed: {source_url}")
    if status == "live" and session.result_source_url:
        previous_laps = max((row.laps or 0 for row in existing), default=0)
        latest_laps = max((int(row["laps"] or 0) for row in incoming), default=0)
        if latest_laps < previous_laps:
            raise ValueError(f"Race laps regressed: {source_url}")


def enrich_race_results(
    db: Session,
    season_id: int,
    year: int,
    *,
    event_id: int | None = None,
) -> int:
    """Pull each race's latest available race-hour Classification + Analysis
    CSVs from Al Kamel and stamp matching SessionResult rows with FL_TIME
    (best_lap), pit_stops, and lap count if Wikipedia missed it.
    Returns the count of rows touched."""
    season_param = _season_param_for_year(year)
    if season_param is None:
        return 0
    events = _event_options_for_season(season_param)
    if not events:
        return 0
    by_round = {r: ev for r, ev in events}

    updated = 0
    event_query = db.query(models.Event).filter(
        models.Event.season_id == season_id
    )
    if event_id is not None:
        event_query = event_query.filter(models.Event.id == event_id)
    for ev in event_query.all():
        evvent_param = by_round.get(ev.round)
        if evvent_param is None:
            continue
        race_session = (
            db.query(models.Session)
            .filter(
                models.Session.event_id == ev.id,
                models.Session.type == "RACE",
            )
            .first()
        )
        if race_session is None:
            continue
        results = (
            db.query(models.SessionResult)
            .options(joinedload(models.SessionResult.car))
            .filter(models.SessionResult.session_id == race_session.id)
            .all()
        )
        # `results` may be partial when Wikipedia's per-round article
        # is still a stub right after the race — only winners present.
        # Pre-fetch every Car for this season so pit-events and
        # classification-row creation can resolve a car_id without
        # depending on a pre-existing SessionResult row.
        by_car_number = {r.car.number: r for r in results}
        season_cars = (
            db.query(models.Car)
            .options(joinedload(models.Car.race_class))
            .filter(models.Car.season_id == season_id)
            .all()
        )
        car_by_number = {c.number: c for c in season_cars}
        crew_by_number: dict[str, list[models.Driver]] = {}
        for car, driver in (
            db.query(models.Car, models.Driver)
            .join(models.CarDriver, models.CarDriver.car_id == models.Car.id)
            .join(models.Driver, models.CarDriver.driver_id == models.Driver.id)
            .filter(models.Car.season_id == season_id)
        ):
            crew_by_number.setdefault(car.number, []).append(driver)

        race_csvs = _list_race_csvs(
            season_param, evvent_param,
            race_session.result_source_url
            if race_session.result_status in ("completed", "final") else None,
        )
        if race_csvs is None:
            continue
        stamp, classification_url, analysis_url = race_csvs
        start = _weekend_start(ev, stamp, tz_for_circuit(ev.circuit.name))
        try:
            classification_rows = _parse_race_classification(
                _fetch(classification_url)
            )
        except httpx.HTTPError:
            if db.info.get("require_official_timing"):
                raise
            continue
        if not classification_rows:
            if db.info.get("require_official_timing"):
                raise ValueError(f"Empty race classification: {classification_url}")
            continue

        incoming_status = race_result_status(classification_url, ev.name)
        for classification in classification_rows:
            classification["drivers"] = canonical_race_lineup(
                classification.get("drivers", ""), crew_by_number.get(classification["number"], [])
            )
        validate_race_snapshot(race_session, results, classification_rows,
                               incoming_status, classification_url, car_by_number,
                               allow_guest_entries=bool(re.search(r"24\s+Hours", ev.name, re.I)))
        guest_numbers = [row["number"] for row in classification_rows if row["number"] not in car_by_number]
        if guest_numbers:
            import structlog
            structlog.get_logger(__name__).info("race_guest_entries_untracked", event_id=ev.id,
                                                car_numbers=guest_numbers)
        from app.ingest.revisions import record_revision
        # Archive completed publications only; five-minute live snapshots need
        # not grow a permanent history throughout a 24-hour race.
        if incoming_status in ("completed", "final"):
            record_revision(db, scope=f"race:{race_session.id}", source_url=classification_url,
                            payload={"status": incoming_status, "rows": classification_rows})
        race_session.result_status = incoming_status
        if race_session.start_time is None:
            race_session.start_time = start
        race_session.result_source_url = classification_url
        race_session.results_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

        for existing in results:
            if by_car_number[existing.car.number] is not existing:
                db.delete(existing)
                updated += 1

        pit_counts: dict[str, int] = {}
        pit_events: list[dict] = []
        analysis_laps: list[dict[str, str]] = []
        top_speed_by_car: dict[str, float] = {}
        if analysis_url:
            try:
                analysis_text = _fetch(analysis_url)
            except httpx.HTTPError:
                if db.info.get("require_official_timing"):
                    raise
                analysis_text = ""
            if analysis_text:
                pit_events = _parse_pit_events(analysis_text)
                for ev_row in pit_events:
                    pit_counts[ev_row["number"]] = (
                        pit_counts.get(ev_row["number"], 0) + 1
                    )
                # Walk every lap row and keep the per-car peak
                # TOP_SPEED reading. Same source as the V-max API
                # response — but stored to DB so the request path
                # doesn't have to refetch a 1-2 MB CSV.
                analysis_laps = _parse_lap_analysis(analysis_text)
                for lap in analysis_laps:
                    raw = lap.get("top_speed") or ""
                    try:
                        v = float(raw)
                    except ValueError:
                        continue
                    if v <= 0:
                        continue
                    num = lap["number"]
                    prev = top_speed_by_car.get(num)
                    if prev is None or v > prev:
                        top_speed_by_car[num] = v

        # Replace pit_stop_events for this session — idempotent on
        # re-ingest. Resolve car_id via the season-wide Car map so we
        # capture stops for every car, not just those that already
        # have a SessionResult row.
        if pit_events:
            db.query(models.PitStopEvent).filter(
                models.PitStopEvent.session_id == race_session.id
            ).delete(synchronize_session=False)
            for ev_row in pit_events:
                car = car_by_number.get(ev_row["number"])
                if car is None:
                    continue
                db.add(
                    models.PitStopEvent(
                        session_id=race_session.id,
                        car_id=car.id,
                        lap_number=ev_row["lap"],
                        duration_ms=ev_row["duration_ms"],
                    )
                )

        for r in classification_rows:
            row = by_car_number.get(r["number"])

            # ---- Create the SessionResult row when Wikipedia hasn't
            # populated the per-round classification table yet. Look
            # up the car by (number, season) so we don't accidentally
            # match a different season's #20 entry.
            # class_position and points_awarded aren't stored on the
            # model — the API layer computes them on read from the
            # overall position + race_class. ----
            if row is None:
                car = car_by_number.get(r["number"])
                if car is None:
                    continue
                try:
                    pos_int = int(r["position"])
                except ValueError:
                    if is_classified(r["status"]):
                        raise ValueError(f"Missing classified position: {classification_url}")
                    pos_int = 0
                if not is_classified(r["status"]):
                    pos_int = 0
                try:
                    laps_int = int(r["laps"]) if r["laps"] else None
                except ValueError:
                    laps_int = None
                row = models.SessionResult(
                    session_id=race_session.id,
                    car_id=car.id,
                    position=pos_int,
                    laps=laps_int,
                    gap=r["gap"] or None,
                    best_lap=r["best_lap"] or None,
                    status=r["status"] or None,
                    drivers=r.get("drivers") or None,
                    pit_stops=pit_counts.get(r["number"]),
                    top_speed_kph=top_speed_by_car.get(r["number"]),
                )
                db.add(row)
                by_car_number[r["number"]] = row
                updated += 1
                continue

            if _apply_race_classification(
                row,
                r,
                pit_stops=pit_counts.get(r["number"]),
                top_speed_kph=top_speed_by_car.get(r["number"]),
            ):
                updated += 1

        # ---- Pre-compute the lap chart payload for /lap-chart so the
        # endpoint never has to refetch + reparse the analysis CSV at
        # request time. Done after SessionResult rows are settled (the
        # chart pulls driver names from r.drivers). Local import keeps
        # alkamel.py free of an app-level cyclic dep on app.lap_chart
        # (which itself imports alkamel for the parser helpers). ----
        from app.lap_chart import compute_lap_chart

        db.flush()
        try:
            chart = compute_lap_chart(db, race_session, laps=analysis_laps)
        except Exception:  # noqa: BLE001 — one bad race shouldn't kill the whole season ingest
            chart = None
        if chart is not None:
            race_session.lap_chart_json = chart.model_dump_json(by_alias=False)

    # Provenance and lap charts can change without result telemetry changing.
    db.commit()
    return updated


def enrich_race_seasons(
    db: Session, years: Iterable[int]
) -> dict[int, int]:
    """Bulk race-enrichment helper — {year: rows_updated}."""
    out: dict[int, int] = {}
    for y in years:
        season = (
            db.query(models.Season).filter(models.Season.year == y).first()
        )
        if season is None:
            continue
        out[y] = enrich_race_results(db, season.id, y)
    return out


def enrich_session_weather(
    db: Session,
    season_id: int,
    year: int,
    *,
    event_id: int | None = None,
    session_types: set[str] | None = None,
) -> int:
    """Walk every Session for the season, locate its 26_Weather CSV
    and stash the median air/track temps + humidity + wind + a rain
    flag onto the Session row. Returns the number of session rows
    updated. Idempotent — re-runs overwrite stale readings."""
    season_param = _season_param_for_year(year)
    if season_param is None:
        return 0
    events = _event_options_for_season(season_param)
    if not events:
        return 0
    by_round = {r: ev for r, ev in events}

    updated = 0
    event_query = db.query(models.Event).filter(
        models.Event.season_id == season_id
    )
    if event_id is not None:
        event_query = event_query.filter(models.Event.id == event_id)
    for ev in event_query.all():
        evvent_param = by_round.get(ev.round)
        if evvent_param is None:
            continue
        sessions = (
            db.query(models.Session)
            .filter(models.Session.event_id == ev.id)
            .all()
        )
        for s in sessions:
            if session_types is not None and s.type not in session_types:
                continue
            try:
                summary = fetch_session_weather(season_param, evvent_param, s.type)
            except httpx.HTTPError:
                summary = None
            if summary is None:
                continue
            air = summary.get("air_temp_c")
            track = summary.get("track_temp_c")
            hum = summary.get("humidity_pct")
            wind = summary.get("wind_kph")
            rain = bool(summary.get("rain"))
            if (
                s.air_temp_c == air
                and s.track_temp_c == track
                and s.humidity_pct == hum
                and s.wind_kph == wind
                and bool(s.rain) == rain
            ):
                continue
            s.air_temp_c = air
            s.track_temp_c = track
            s.humidity_pct = hum
            s.wind_kph = wind
            s.rain = rain
            updated += 1
    if updated:
        db.commit()
    return updated


def enrich_weather_seasons(
    db: Session, years: Iterable[int]
) -> dict[int, int]:
    """Bulk weather-enrichment helper — {year: rows_updated}."""
    out: dict[int, int] = {}
    for y in years:
        season = (
            db.query(models.Season).filter(models.Season.year == y).first()
        )
        if season is None:
            continue
        out[y] = enrich_session_weather(db, season.id, y)
    return out
