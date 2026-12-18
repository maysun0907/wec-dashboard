"""Ingest the current championship tables published by FIA WEC.

The official season page renders all four modern WEC championships in its
HTML: Hypercar drivers and manufacturers, plus LMGT3 drivers and per-car
teams. This module parses those tables and resolves their public names back
to the season roster before replacing any database rows.

No partial write is allowed. Every table, car, driver and manufacturer is
resolved first; only then are the season's standings replaced.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Literal, NotRequired, TypedDict

from bs4 import BeautifulSoup, Tag
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app import models
from app.rounds import driver_in_round
from app.ingest.change_detection import fetch_text
from app.ingest.snapshot import documents

BASE_URL = "https://www.fiawec.com"
USER_AGENT = "wec-dashboard/0.1 (open-source dashboard for FIA WEC fans)"

# The 2026 Monza final LMGT3 driver classification explicitly identifies
# Martin Berry at P17/31. FIA's HTML can leave his name and number blank.
MONZA_LMGT3_FINAL = (
    "https://files.alkamelcloud.com/wec/results/15_2026/"
    "08_AUTODROMO%20NAZIONALE%20DI%20MONZA/689_FIA%20WEC/"
    "ZZ_Final%20Championship%20Points/"
    "04_2026_FIA_Endurance_Trophy_for_LMGT3_Drivers_After_Monza.pdf"
)
MONZA_BERRY_POINTS = ("0", "1", "0", "8", "8", "0", "8", "6")

StandingKind = Literal["drivers", "manufacturers", "teams"]


class PublishedStanding(TypedDict):
    kind: StandingKind
    race_class: str
    position: int
    points: float
    name: str
    car_number: str | None
    identity_source_url: NotRequired[str]


_REQUIRED_TABLES: set[tuple[StandingKind, str]] = {
    ("drivers", "HYPERCAR"),
    ("manufacturers", "HYPERCAR"),
    ("drivers", "LMGT3"),
    ("teams", "LMGT3"),
}


def fetch_season_page(year: int) -> str:
    url = f"{BASE_URL}/en/season/{year}"
    html = fetch_text(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en",
        },
        timeout=30,
    )
    # The optional profile pass can use the same roster within this refresh.
    cache = documents.get()
    if cache is not None:
        cache[url] = html
    return html


def _table_identity(title: str) -> tuple[StandingKind, str] | None:
    normalized = " ".join(title.casefold().split())
    if "hypercar" in normalized and "manufacturer" in normalized:
        return "manufacturers", "HYPERCAR"
    if "hypercar" in normalized and "driver" in normalized:
        return "drivers", "HYPERCAR"
    if "lmgt3" in normalized and "team" in normalized:
        return "teams", "LMGT3"
    if "lmgt3" in normalized and "driver" in normalized:
        return "drivers", "LMGT3"
    return None


def _column_index(headers: list[str], *names: str) -> int | None:
    normalized = [" ".join(h.casefold().split()) for h in headers]
    for name in names:
        if name in normalized:
            return normalized.index(name)
    return None


def _parse_position(value: str) -> int:
    match = re.search(r"\d+", value)
    if match is None:
        raise ValueError(f"invalid standings position: {value!r}")
    return int(match.group())


def _parse_points(value: str) -> float:
    cleaned = value.replace(",", "").strip()
    # Penalties can produce a negative published championship total.
    cleaned = cleaned.replace("−", "-")
    match = re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned)
    if match is None:
        raise ValueError(f"invalid standings points: {value!r}")
    return float(cleaned)


def _row_values(
    table: Tag,
    kind: StandingKind,
    race_class: str,
    *,
    repair_monza_lmgt3: bool = False,
) -> list[PublishedStanding]:
    header_row = table.select_one("thead tr")
    if header_row is None:
        raise ValueError(f"{race_class} {kind} table has no header")
    headers = [
        cell.get_text(" ", strip=True)
        for cell in header_row.find_all(["th", "td"], recursive=False)
    ]
    position_col = _column_index(headers, "pos.", "pos")
    points_col = _column_index(headers, "total points", "points")
    number_col = _column_index(headers, "n°", "no.", "no")
    if position_col is None or points_col is None:
        raise ValueError(f"{race_class} {kind} table has unknown columns")

    if kind == "drivers":
        entity_col = _column_index(headers, "drivers", "driver")
    elif kind == "manufacturers":
        entity_col = _column_index(headers, "manufacturer")
    else:
        entity_col = _column_index(headers, "team")
    if entity_col is None:
        raise ValueError(f"{race_class} {kind} table has no entity column")
    if kind in {"drivers", "teams"} and number_col is None:
        raise ValueError(f"{race_class} {kind} table has no car number")

    out: list[PublishedStanding] = []
    repaired = False
    for tr in table.select("tbody tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        required_index = max(position_col, points_col, entity_col)
        if number_col is not None:
            required_index = max(required_index, number_col)
        if len(cells) <= required_index:
            raise ValueError(f"short row in {race_class} {kind} table")

        position = _parse_position(cells[position_col].get_text(" ", strip=True))
        points = _parse_points(cells[points_col].get_text(" ", strip=True))
        car_number = None
        if number_col is not None:
            car_number = cells[number_col].get_text(" ", strip=True).removeprefix("#").strip()

        identity_source_url = None
        if kind == "drivers":
            names = [
                link.get_text(" ", strip=True)
                for link in cells[entity_col].select('a[href*="/driver/"]')
                if link.get_text(" ", strip=True)
            ]
            if (repair_monza_lmgt3 and race_class == "LMGT3"
                    and not car_number and not cells[entity_col].get_text(" ", strip=True)
                    and (position, points) == (17, 31)
                    and tuple(cell.get_text(" ", strip=True)
                              for cell in cells[entity_col + 1:points_col]) == MONZA_BERRY_POINTS):
                if repaired:
                    raise ValueError("duplicate anonymous 2026 Monza LMGT3 standing")
                car_number, names = "61", ["MARTIN BERRY"]
                identity_source_url = MONZA_LMGT3_FINAL
                repaired = True
        else:
            names = [cells[entity_col].get_text(" ", strip=True)]
        if number_col is not None and not car_number:
            raise ValueError(f"missing car number in {race_class} {kind}")
        if not names or not names[0]:
            if kind == "drivers":
                raise ValueError(f"driver links missing in {race_class} standings row")
            raise ValueError(f"missing name in {race_class} {kind} row")

        for name in names:
            standing: PublishedStanding = {
                "kind": kind,
                "race_class": race_class,
                "position": position,
                "points": points,
                "name": name,
                "car_number": car_number,
            }
            if identity_source_url:
                standing["identity_source_url"] = identity_source_url
            out.append(standing)
    if not out:
        raise ValueError(f"{race_class} {kind} table parsed zero rows")
    if repaired:
        peers = {_normalize_name(row["name"]) for row in out
                 if (row["car_number"], row["position"], row["points"]) == ("61", 17, 31)}
        if peers != {"martin berry", "maxime martin", "rui andrade"}:
            raise ValueError("2026 Monza LMGT3 standings no longer match the verified repair")
    return out


def parse_published_standings(html: str, *, repair_monza_lmgt3: bool = False) -> list[PublishedStanding]:
    soup = BeautifulSoup(html, "lxml")
    tables: dict[tuple[StandingKind, str], Tag] = {}
    for button in soup.find_all("button"):
        title = button.get_text(" ", strip=True)
        identity = _table_identity(title)
        if identity is None:
            continue
        table = button.find_next("table")
        if table is None or not isinstance(table, Tag):
            raise ValueError(f"standings table missing after {title!r}")
        if identity in tables:
            raise ValueError(f"duplicate FIA WEC standings table: {identity}")
        tables[identity] = table

    missing = sorted(_REQUIRED_TABLES - set(tables))
    if missing:
        labels = ", ".join(f"{race_class} {kind}" for kind, race_class in missing)
        raise ValueError(f"missing FIA WEC standings tables: {labels}")

    rows: list[PublishedStanding] = []
    for (kind, race_class), table in tables.items():
        rows.extend(_row_values(table, kind, race_class, repair_monza_lmgt3=repair_monza_lmgt3))

    seen: set[tuple[str, str, str, str | None]] = set()
    for row in rows:
        key = (
            row["kind"],
            row["race_class"],
            row["name"],
            row["car_number"],
        )
        if key in seen:
            raise ValueError(f"duplicate FIA WEC standings row: {key}")
        seen.add(key)
    return rows


def _normalize_name(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_like = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(re.findall(r"[a-z0-9]+", ascii_like.casefold()))


def _resolve_driver(
    published_name: str,
    candidates: list[models.Driver],
    race_class: str,
    car_number: str,
    class_candidates: list[models.Driver] | None = None,
) -> models.Driver:
    normalized = _normalize_name(published_name)
    exact = [
        driver
        for driver in candidates
        if _normalize_name(driver.name) == normalized
    ]
    # The championship can retain a former / event-specific car number for
    # substitutes. Driver points belong to the person, not that car. Only
    # accept an unambiguous full-name match within this season and class;
    # never broaden the surname fallback beyond the published car's crew.
    class_exact = {
        driver.id: driver for driver in (class_candidates or [])
        if _normalize_name(driver.name) == normalized
    }
    if len(exact) > 1 or len(class_exact) > 1:
        raise ValueError(f"ambiguous {race_class} driver {published_name!r}")
    if len(exact) == 1:
        return exact[0]
    if len(class_exact) == 1:
        return next(iter(class_exact.values()))

    surname = normalized.split()[-1] if normalized else ""
    surname_matches = [
        driver
        for driver in candidates
        if _normalize_name(driver.name).split()[-1] == surname
    ]
    if len(surname_matches) == 1:
        return surname_matches[0]
    raise ValueError(
        f"cannot resolve {race_class} #{car_number} driver {published_name!r}"
    )


def _published_driver(db: Session, name: str, html: str, year: int) -> models.Driver:
    """Verify an out-of-roster identity without inventing race attendance."""
    from app.ingest.fiawec_profiles import parse_profile
    from app.ingest.alkamel import _format_driver_name
    normalized = _normalize_name(name)
    # Do not use aliases or surname matching across unrelated rosters.
    links = {
        link["href"] for link in BeautifulSoup(html, "lxml").select("a[href]")
        if _normalize_name(link.get_text(" ", strip=True)) == normalized
        and re.fullmatch(rf"/en/driver/{year}/\d+", link["href"])
    }
    if len(links) != 1:
        raise ValueError(f"cannot verify published driver {name!r}")
    url = BASE_URL + next(iter(links))
    # Profile identity must agree, not merely its link label on the table.
    profile = fetch_text(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en"}, timeout=30)
    parse_profile(profile, name, datetime.now(timezone.utc).date())
    matches = [d for d in db.query(models.Driver) if _normalize_name(d.name) == normalized]
    if len(matches) > 1:
        raise ValueError(f"ambiguous published driver {name!r}")
    if matches:
        return matches[0]
    driver = models.Driver(name=_format_driver_name(name))
    db.add(driver)
    db.flush()
    return driver


def ingest_fiawec_standings(
    db: Session,
    season_id: int,
    year: int,
    after_event_id: int,
    *,
    html: str | None = None,
) -> dict[str, int]:
    """Replace one season's standings with the current official tables."""
    html = html or fetch_season_page(year)
    after_event = (
        db.query(models.Event)
        .filter(models.Event.id == after_event_id, models.Event.season_id == season_id)
        .one_or_none()
    )
    if after_event is None:
        raise ValueError(f"unknown standings event id: {after_event_id}")
    repair_monza_lmgt3 = year == 2026 and after_event.round == 8 and "monza" in after_event.name.casefold()
    published = parse_published_standings(html, repair_monza_lmgt3=repair_monza_lmgt3)

    race_class_ids = {
        name: race_class_id
        for name, race_class_id in (
            db.query(models.RaceClass.name, models.RaceClass.id).all()
        )
    }
    for race_class in {row["race_class"] for row in published}:
        if race_class not in race_class_ids:
            raise ValueError(f"unknown standings class: {race_class}")

    cars_by_key: dict[tuple[str, str], models.Car] = {}
    for car, race_class in (
        db.query(models.Car, models.RaceClass)
        .join(
            models.RaceClass,
            models.Car.race_class_id == models.RaceClass.id,
        )
        .filter(models.Car.season_id == season_id, models.Car.is_guest.is_(False))
        .all()
    ):
        cars_by_key[(race_class.name, car.number)] = car

    drivers_by_car: dict[tuple[str, str], list[models.Driver]] = {}
    drivers_by_class: dict[str, dict[int, models.Driver]] = {}
    completed_rounds = {
        round_number
        for (round_number,) in (
            db.query(models.Event.round)
            .filter(
                models.Event.season_id == season_id,
                models.Event.round <= after_event.round,
            )
            .all()
        )
    }
    expected_driver_rows: set[tuple[int, int]] = set()
    driver_names: dict[int, str] = {}
    for car_driver, driver, car, race_class in (
        db.query(
            models.CarDriver,
            models.Driver,
            models.Car,
            models.RaceClass,
        )
        .join(
            models.Driver,
            models.CarDriver.driver_id == models.Driver.id,
        )
        .join(models.Car, models.Car.id == models.CarDriver.car_id)
        .join(
            models.RaceClass,
            models.RaceClass.id == models.Car.race_class_id,
        )
        .filter(models.CarDriver.season_id == season_id, models.Car.is_guest.is_(False))
        .all()
    ):
        drivers_by_car.setdefault((race_class.name, car.number), []).append(
            driver
        )
        driver_names[driver.id] = driver.name
        drivers_by_class.setdefault(race_class.name, {})[driver.id] = driver
        if any(
            driver_in_round(car_driver.rounds, round_number)
            for round_number in completed_rounds
        ):
            expected_driver_rows.add((driver.id, car.race_class_id))

    manufacturers = {
        _normalize_name(manufacturer.name): manufacturer
        for manufacturer in db.query(models.Manufacturer).all()
    }

    driver_values: list[tuple[int, int, int, float]] = []
    published_cars: dict[tuple[int, int], int] = {}
    outside_roster: dict[tuple[str, str], set[int]] = {}
    resolved_by_car: dict[tuple[str, str], set[int]] = {}
    team_values: list[tuple[int, int, int, float, str]] = []
    manufacturer_values: list[tuple[int, int, int, float]] = []

    for row in published:
        race_class = row["race_class"]
        race_class_id = race_class_ids[race_class]
        if row["kind"] == "drivers":
            car_number = row["car_number"]
            if car_number is None:
                raise ValueError(f"missing car number for driver {row['name']!r}")
            candidates = drivers_by_car.get((race_class, car_number), [])
            try:
                driver = _resolve_driver(
                    row["name"], candidates, race_class, car_number,
                    list(drivers_by_class.get(race_class, {}).values()),
                )
            except ValueError as exc:
                key = (race_class, car_number)
                crew_ids = {d.id for d in candidates}
                published_crew = [r for r in published if r["kind"] == "drivers"
                                  and (r["race_class"], r["car_number"]) == key]
                # A verified replacement may occupy an existing crew slot.
                # Missing links, extra drivers, unknown cars and cross-class
                # substitutions still reject the entire snapshot.
                other_class = any(_normalize_name(d.name) == _normalize_name(row["name"])
                                  for cls, ds in drivers_by_class.items() if cls != race_class
                                  for d in ds.values())
                if (not str(exc).startswith("cannot resolve") or key not in cars_by_key
                        or not crew_ids or len(published_crew) != len(crew_ids)
                        or other_class):
                    raise
                driver = _published_driver(db, row["name"], html, year)
                outside_roster.setdefault(key, set()).add(driver.id)
                driver_names[driver.id] = driver.name
            key = (race_class, car_number)
            resolved_by_car.setdefault(key, set()).add(driver.id)
            car = cars_by_key.get(key)
            if car is not None:
                published_cars[(driver.id, race_class_id)] = car.id
            driver_values.append(
                (driver.id, race_class_id, row["position"], row["points"])
            )
        elif row["kind"] == "teams":
            car_number = row["car_number"]
            if car_number is None:
                raise ValueError(f"missing car number for team {row['name']!r}")
            car = cars_by_key.get((race_class, car_number))
            if car is None:
                raise ValueError(
                    f"cannot resolve {race_class} team car #{car_number}"
                )
            team_values.append(
                (
                    car.team_id,
                    race_class_id,
                    row["position"],
                    row["points"],
                    car_number,
                )
            )
        else:
            manufacturer = manufacturers.get(_normalize_name(row["name"]))
            if manufacturer is None:
                raise ValueError(
                    f"cannot resolve manufacturer {row['name']!r}"
                )
            manufacturer_values.append(
                (
                    manufacturer.id,
                    race_class_id,
                    row["position"],
                    row["points"],
                )
            )

    unique_driver_rows = {
        (driver_id, class_id)
        for driver_id, class_id, _, _ in driver_values
    }
    if len(unique_driver_rows) != len(driver_values):
        raise ValueError("one driver resolved to multiple FIA WEC standings rows")
    for key, replacements in outside_roster.items():
        class_id = race_class_ids[key[0]]
        crew_ids = {d.id for d in drivers_by_car[key]}
        missing = {did for did in crew_ids if (did, class_id) not in unique_driver_rows}
        if len(missing) != len(replacements) or len(resolved_by_car[key]) != len(crew_ids):
            raise ValueError(f"unbalanced published driver replacement: {key}")
        expected_driver_rows.difference_update((did, class_id) for did in missing)
        expected_driver_rows.update((did, class_id) for did in replacements)
        import structlog
        structlog.get_logger(__name__).warning(
            "standings_roster_disagreement", race_class=key[0], car_number=key[1],
            roster_names=sorted(driver_names[did] for did in missing),
            published_names=sorted(driver_names[did] for did in replacements),
        )
    if unique_driver_rows != expected_driver_rows:
        missing = sorted(
            driver_names[driver_id]
            for driver_id, _ in expected_driver_rows - unique_driver_rows
        )
        unexpected = sorted(
            driver_names[driver_id]
            for driver_id, _ in unique_driver_rows - expected_driver_rows
        )
        raise ValueError(
            "driver standings do not match the completed-round roster: "
            f"missing={missing}, unexpected={unexpected}"
        )

    lmgt3_id = race_class_ids["LMGT3"]
    expected_team_cars = {
        car_number
        for (car_number,) in (
            db.query(models.Car.number)
            .filter(
                models.Car.season_id == season_id,
                models.Car.race_class_id == lmgt3_id,
                models.Car.is_guest.is_(False),
            )
            .all()
        )
    }
    published_team_cars = {value[4] for value in team_values}
    if (
        published_team_cars != expected_team_cars
        or len(team_values) != len(expected_team_cars)
    ):
        raise ValueError(
            "LMGT3 team standings cars do not match the season grid: "
            f"published={sorted(published_team_cars)}, "
            f"expected={sorted(expected_team_cars)}"
        )

    hypercar_id = race_class_ids["HYPERCAR"]
    expected_manufacturers = {
        manufacturer_id
        for (manufacturer_id,) in (
            db.query(models.Team.manufacturer_id)
            .join(models.Car, models.Car.team_id == models.Team.id)
            .filter(
                models.Car.season_id == season_id,
                models.Car.race_class_id == hypercar_id,
                models.Car.is_guest.is_(False),
                models.Team.manufacturer_id.is_not(None),
            )
            .distinct()
            .all()
        )
    }
    published_manufacturers = {value[0] for value in manufacturer_values}
    if (
        published_manufacturers != expected_manufacturers
        or len(manufacturer_values) != len(expected_manufacturers)
    ):
        manufacturer_names = {
            manufacturer.id: manufacturer.name
            for manufacturer in db.query(models.Manufacturer).all()
        }
        published_names = sorted(
            manufacturer_names[mid] for mid in published_manufacturers
        )
        expected_names = sorted(
            manufacturer_names[mid] for mid in expected_manufacturers
        )
        raise ValueError(
            "Hypercar manufacturer standings do not match the season grid: "
            f"published={published_names}, expected={expected_names}"
        )

    from app.ingest.revisions import record_revision
    record_revision(db, scope=f"standings:{year}",
                    source_url=f"{BASE_URL}/en/season/{year}", payload=published)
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
    db.add_all(
        [
            models.StandingDriver(
                season_id=season_id,
                driver_id=driver_id,
                car_id=published_cars.get((driver_id, race_class_id)),
                race_class_id=race_class_id,
                after_event_id=after_event_id,
                position=position,
                points=points,
            )
            for driver_id, race_class_id, position, points in driver_values
        ]
    )
    db.add_all(
        [
            models.StandingTeam(
                season_id=season_id,
                team_id=team_id,
                race_class_id=race_class_id,
                after_event_id=after_event_id,
                position=position,
                points=points,
                car_number=car_number,
            )
            for team_id, race_class_id, position, points, car_number in team_values
        ]
    )
    db.add_all(
        [
            models.StandingManufacturer(
                season_id=season_id,
                manufacturer_id=manufacturer_id,
                race_class_id=race_class_id,
                after_event_id=after_event_id,
                position=position,
                points=points,
            )
            for manufacturer_id, race_class_id, position, points in manufacturer_values
        ]
    )
    db.flush()
    return {
        "drivers": len(driver_values),
        "manufacturers": len(manufacturer_values),
        "teams": len(team_values),
    }
