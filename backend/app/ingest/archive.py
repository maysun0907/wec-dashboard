"""Bounded archive correction checks, kept out of live-session collection."""
from datetime import datetime

from bs4 import BeautifulSoup
from sqlalchemy import delete, func

from app import models
from app.db import engine, SessionLocal
from app.ingest.public_cache import _championship_revision, stage_public_cache
from app.ingest.snapshot import source_snapshot
from app.ingest.revisions import record_revision


def archive_year_for(years: list[int], now: datetime) -> int | None:
    years = sorted(set(years) - {now.year}, reverse=True)
    years = [year for year in years if year < now.year]
    if not years:
        return None
    # Revisit the preceding season daily during the appeal/off-season window.
    # Later, rotate all archives without making every cron scrape 14 seasons.
    if now.month <= 4 and now.year - 1 in years:
        return now.year - 1
    return years[now.date().toordinal() % len(years)]


@source_snapshot
def refresh_archive(year: int):
    from app.ingest.wikipedia import fetch_html, url_for_year, _ingest_standings, _last_completed_event_id
    from app.ingest.fiawec_standings import BASE_URL, fetch_season_page, ingest_fiawec_standings
    from app.ingest.alkamel import enrich_race_results

    # Do not silently switch an official table to an encyclopedia at New
    # Year: the latter lacks the published per-driver car attribution.
    official = year >= 2026
    url = f"{BASE_URL}/en/season/{year}" if official else url_for_year(year)
    html = fetch_season_page(year) if official else fetch_html(url)
    with engine.connect() as connection:
        with connection.begin():
            with SessionLocal(bind=connection, join_transaction_mode="create_savepoint") as db:
                season = db.query(models.Season).filter_by(year=year).one()
                previous = _championship_revision(db, season.id)
                standings_models = (models.StandingDriver, models.StandingTeam, models.StandingManufacturer)
                def coverage():
                    result = {}
                    for model in standings_models:
                        # Repeated rows for a driver transferring between cars
                        # are not additional championship participants.
                        key = (model.driver_id.distinct()
                               if model is models.StandingDriver else model.id)
                        for class_id, count in (db.query(model.race_class_id, func.count(key))
                                                .filter(model.season_id == season.id)
                                                .group_by(model.race_class_id)):
                            result[model.__tablename__, class_id] = count
                    return result
                before = coverage()
                if official:
                    counts = ingest_fiawec_standings(
                        db, season.id, year, _last_completed_event_id(db, season.id), html=html)
                else:
                    for model in standings_models:
                        db.execute(delete(model).where(model.season_id == season.id))
                    counts = _ingest_standings(BeautifulSoup(html, "lxml"), db, season.id,
                        {rc.name: rc.id for rc in db.query(models.RaceClass)}, year)
                after = coverage()
                if not after or any(after.get(key, 0) < count for key, count in before.items()):
                    raise ValueError(f"Archive standings coverage decreased: {year}")
                payload = {}
                for model in standings_models:
                    fields = [c.name for c in model.__table__.columns if c.name != "id"]
                    payload[model.__tablename__] = sorted(
                        [{f: getattr(row, f) for f in fields} for row in
                         db.query(model).filter(model.season_id == season.id)], key=str)
                record_revision(db, scope=f"archive-standings:{year}", source_url=url, payload=payload)
                db.info["require_official_timing"] = True
                race_rows = enrich_race_results(db, season.id, year)
                # No roster or calendar is imported here. Do not publish a
                # first-seen catalog or invalidate every career on a no-op.
                stage_public_cache(
                    db, year,
                    include_championship=previous != _championship_revision(db, season.id),
                )
                db.commit()
                return {**counts, "race_rows": race_rows}


def run_archive_check(now: datetime):
    with SessionLocal() as db:
        years = [year for (year,) in db.query(models.Season.year).all()]
    year = archive_year_for(years, now)
    return {"year": year, **(refresh_archive(year) if year is not None else {})}
