"""One-off historical reconciliation. Run as a module; writes require --apply.

Load official files before obtaining the collector lock. Every change, including
the original snapshots, is in one outer transaction. A rerun skips the repair.
"""
from datetime import date

from sqlalchemy import select

from app import models as m
from app.db import engine, SessionLocal
from app.ingest import alkamel as timing
from app.ingest.event_entries import apply_event_entries
from app.ingest.revisions import record_revision
from app.ingest.scheduled import scheduler_lock
from app.ingest.snapshot import source_snapshot

SCOPE = "archive-reconciliation:2012-2025:v1"
RACES = {(2013, 6): 29, (2017, 9): 26}


def _snapshot(row):
    return {c.name: value.isoformat() if isinstance(value := getattr(row, c.name), date) else value
            for c in row.__table__.columns if c.name != "lap_chart_json"}


def _load_sources():
    calendar = {}
    for year in range(2012, 2026):
        if year == 2018:  # 2018/19 is keyed by ending year.
            continue
        key = timing._season_param_for_year(year)
        if not key:
            raise ValueError(f"Missing season {year}")
        calendar[year] = timing.archive_starts(key)
    practices = {}
    for rnd in range(5, 9):
        params = timing.resolve_event_params(2013, rnd)
        for item in timing._list_session_csvs(*params):
            kind = item[0]
            if kind not in {"FP1", "FP2", "FP3"}:
                continue
            rows, _, _ = timing._practice_snapshot([item])
            if len(rows) != (29 if rnd == 6 else 28) or (rnd, kind) in practices:
                raise ValueError(f"Unexpected practice coverage {rnd} {kind}")
            practices[rnd, kind] = rows
    if len(practices) != 11:
        raise ValueError("Incomplete practice archive")
    races = {}
    for key, expected in RACES.items():
        selected = timing._list_race_csvs(*timing.resolve_event_params(*key))
        if not selected:
            raise ValueError(f"Missing classification {key}")
        raw = timing._fetch(selected[1])
        if len(timing._parse_race_classification(raw)) != expected:
            raise ValueError(f"Unexpected race coverage {key}")
        races[key] = raw
    return calendar, practices, races


def _deduplicate(db, original):
    seen = set()
    standings = (select(m.StandingDriver).join(m.Season)
                 .where(m.Season.year.between(2012, 2025)).order_by(m.StandingDriver.id))
    for row in db.scalars(standings):
        key = (row.season_id, row.race_class_id, row.driver_id, row.after_event_id,
               row.car_id, row.position, row.points)
        if key in seen:
            original.append(_snapshot(row))
            db.delete(row)
        seen.add(key)


def _move_practices(db, events, practices, original):
    for (rnd, kind), rows in sorted(practices.items()):
        if rnd == 8:
            continue
        target = events[2013, rnd]
        owner = events[2013, rnd + 1]
        session = db.query(m.Session).filter_by(event_id=owner.id, type=kind).one()
        if session.start_time is not None or db.query(m.Session).filter_by(event_id=target.id, type=kind).count():
            raise ValueError("Unexpected practice assignment")
        # A missing guest is not a mismatch; every stored result must match
        # the official classification of its proposed new owner exactly.
        expected = {(r["number"], int(r["position"] or i), r["time"] or None, int(r["laps"] or 0))
                    for i, r in enumerate(rows, 1)}
        stored = {(number, pos, lap, laps or 0) for number, pos, lap, laps in
                  db.query(m.Car.number, m.SessionResult.position, m.SessionResult.best_lap,
                           m.SessionResult.laps).join(m.SessionResult, m.Car.id == m.SessionResult.car_id)
                  .filter(m.SessionResult.session_id == session.id)}
        if len(stored) != (27 if rnd == 6 else 28) or not stored <= expected:
            raise ValueError(f"Unexpected practice results {rnd} {kind}")
        snapshot = _snapshot(session)
        if rnd == 6:
            snapshot["results"] = [_snapshot(r) for r in
                                   db.query(m.SessionResult).filter_by(session_id=session.id)]
        original.append(snapshot)
        session.event_id = target.id
        db.flush()


def _repair(db, calendar, practices, races):
    events = {(year, ev.round): ev for year, ev in
              db.query(m.Season.year, m.Event).join(m.Event, m.Event.season_id == m.Season.id)
              .filter(m.Season.year.between(2012, 2025))}
    original = {"standings": [], "practices": [], "races": [], "starts": []}
    _deduplicate(db, original["standings"])
    _move_practices(db, events, practices, original["practices"])
    if len(original["standings"]) != 21 or len(original["practices"]) != 8:
        raise ValueError("Archive signature changed; review before applying")
    db.info["require_official_timing"] = True
    for key, raw in races.items():
        ev = events[key]
        race = db.query(m.Session).filter_by(event_id=ev.id, type="RACE").one()
        rows = db.query(m.SessionResult).filter_by(session_id=race.id).all()
        if race.result_source_url or len(rows) != (27 if key[0] == 2013 else 25):
            raise ValueError(f"Unexpected prior race coverage: {key}")
        official = {r["number"]: r for r in timing._parse_race_classification(raw)}
        known = {"66": (18, 170), "95": (18, 174), "77": (24, 164), "86": (25, 165)}
        for row in rows:
            number = row.car.number
            parsed = official[number]
            expected = int(parsed["position"]), int(parsed["laps"])
            if key[0] == 2017:
                expected = known.get(number, expected)
            if (row.position, row.laps) != expected:
                raise ValueError(f"Race signature changed: {key} #{number}")
        original["races"].append({"session": _snapshot(race), "results": [_snapshot(r) for r in rows]})
        if key == (2013, 6):
            apply_event_entries(db, ev, timing._parse_csv(raw))
        timing.enrich_race_results(db, ev.season_id, key[0], event_id=ev.id)
        if (race.result_status != "completed" or
                db.query(m.SessionResult).filter_by(session_id=race.id).count() != RACES[key]):
            raise ValueError(f"Incomplete race {key}")
    for rnd, expected in ((6, 87), (8, 84)):
        ev = events[2013, rnd]
        count = timing.ingest_practice_results(db, ev.season_id, 2013, event_id=ev.id)
        if count != expected:
            raise ValueError(f"Incomplete practice {rnd}")
    db.flush()
    missing = db.query(m.Session).join(m.Event).join(m.Season).filter(
        m.Season.year.between(2012, 2025), m.Session.start_time.is_(None)).all()
    by_id = {event.id: key for key, event in events.items()}
    for session in missing:
        year, rnd = by_id[session.event_id]
        original["starts"].append(_snapshot(session))
        if not timing.fill_archive_starts(events[year, rnd], [session], calendar[year][rnd]):
            raise ValueError(f"Cannot establish start {session.id}")
    record_revision(db, scope=SCOPE, source_url=timing.CLOUD_INDEX, payload=original)
    db.commit()
    return {key: len(values) for key, values in original.items()}


@source_snapshot
def reconcile(*, apply=False):
    with SessionLocal() as db:
        if db.query(m.SourceRevision).filter_by(scope=SCOPE).first():
            return {"already_reconciled": True}
    sources = _load_sources()
    with scheduler_lock() as acquired, engine.connect() as connection:
        if not acquired:
            raise RuntimeError("Collector active")
        with connection.begin() as transaction:
            with SessionLocal(bind=connection, join_transaction_mode="create_savepoint") as db:
                if db.query(m.SourceRevision).filter_by(scope=SCOPE).first():
                    return {"already_reconciled": True}
                result = _repair(db, *sources)
            if not apply:
                transaction.rollback()
    return {"applied": apply, **result}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    print(reconcile(**vars(parser.parse_args())))
