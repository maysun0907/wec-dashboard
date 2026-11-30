"""Queue cache invalidation with the data commit, then deliver it separately."""

import json
import os
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.db import SessionLocal
from app.event_revision import event_revision
from app.race_state import completed_race_filter
from app.sitemap import sitemap_inventory

PREFIX = "public-cache:"
RETRY_SCOPE = "public-cache-delivery"
BATCH_SIZE = 32
log = structlog.get_logger(__name__)


def _target() -> tuple[str, str] | None:
    url = os.getenv("CACHE_REVALIDATION_URL")
    secret = os.getenv("CACHE_REVALIDATION_SECRET", "")
    return (url, secret) if url and len(secret) >= 32 else None


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _columns(model, *exclude):
    return [column for column in model.__table__.c if column.key not in exclude]


def _digest(db: Session, *queries) -> str:
    # Auto-generated IDs for rows that get replaced during ingestion and
    # arbitrary database row order are not evidence of a public change.
    digest = sha256()
    for query in queries:
        rows = sorted(json.dumps(tuple(row), default=str, separators=(",", ":"))
                      for row in db.execute(query))
        digest.update(json.dumps(rows, separators=(",", ":")).encode())
    return digest.hexdigest()


def _championship_revision(db: Session, season_id: int) -> str:
    standings = [
        select(*_columns(model, "id")).where(model.season_id == season_id)
        for model in (m.StandingDriver, m.StandingTeam, m.StandingManufacturer)
    ]
    races = (
        select(m.SessionResult.session_id, m.SessionResult.car_id, m.SessionResult.position,
               m.SessionResult.status, m.SessionResult.drivers, m.SessionResult.laps, m.SessionResult.gap)
        .join(m.Session, m.SessionResult.session_id == m.Session.id)
        .join(m.Event, m.Session.event_id == m.Event.id)
        .where(m.Event.season_id == season_id, m.Session.type == "RACE", completed_race_filter())
    )
    return _digest(db, *standings, races)


def _catalog_revision(db: Session, season_id: int) -> str:
    calendar = (
        select(*_columns(m.Event), *_columns(m.Circuit))
        .join(m.Circuit, m.Event.circuit_id == m.Circuit.id)
        .where(m.Event.season_id == season_id)
    )
    entries = (
        select(*_columns(m.Car), *_columns(m.Team), *_columns(m.CarModel),
               *_columns(m.Manufacturer))
        .join(m.Team, m.Car.team_id == m.Team.id)
        .outerjoin(m.CarModel, m.Car.car_model_id == m.CarModel.id)
        .outerjoin(m.Manufacturer, m.Manufacturer.id.in_(
            (m.Team.manufacturer_id, m.CarModel.manufacturer_id)))
        .where(m.Car.season_id == season_id)
    )
    crews = (
        select(*_columns(m.CarDriver, "id"), *_columns(m.Driver))
        .join(m.Driver, m.CarDriver.driver_id == m.Driver.id)
        .where(m.CarDriver.season_id == season_id)
    )
    return _digest(db, calendar, entries, crews)


def _locked_checkpoint(db: Session, scope: str) -> m.IngestCheckpoint | None:
    return db.scalar(select(m.IngestCheckpoint).where(m.IngestCheckpoint.scope == scope)
                     .with_for_update())


def _stage(db: Session, scope: str, revision: str) -> bool:
    checkpoint = _locked_checkpoint(db, PREFIX + scope)
    if checkpoint is not None and checkpoint.manifest.get("revision") == revision:
        return False
    # A unique delivery ID also handles a correction that changes A → B → A
    # while the first notification is in flight.
    manifest = {"revision": revision, "pending": uuid4().hex}
    if checkpoint is None:
        db.add(m.IngestCheckpoint(scope=PREFIX + scope, manifest=manifest, completed_at=_now()))
    else:
        checkpoint.manifest = manifest
        checkpoint.completed_at = _now()
    return True


def stage_public_cache(
    db: Session,
    year: int,
    *,
    event_ids: set[int] | None = None,
    previous_event_ids: set[int] | None = None,
    include_catalog: bool = False,
    include_championship: bool = True,
) -> None:
    """Record materially changed scopes before the enclosing data commit.

    A first observation publishes once to initialize the cache. Reporting is
    optional: a cache/store failure cannot roll back valid sporting data.
    """
    if _target() is None:
        return
    # Flush collection writes outside the best-effort block: a failure to
    # persist the data itself still needs to reject that source snapshot.
    db.flush()
    try:
        with db.begin_nested():
            season_id = db.scalar(select(m.Season.id).where(m.Season.year == year))
            if season_id is None:
                return
            if event_ids is None:
                event_ids = set(db.scalars(select(m.Event.id).where(m.Event.season_id == season_id)))
            event_ids = event_ids | (previous_event_ids or set())
            revisions = {
                f"event:{event_id}": event_revision(db, event_id) or "removed"
                for event_id in event_ids
            }
            if include_championship:
                revisions[f"season:{year}"] = _championship_revision(db, season_id)
            # Timing imports can add guest entries even without a catalog import.
            # Points, names, ordering and lap data don't change URL membership.
            revisions["sitemap"] = sha256(sitemap_inventory(db).model_dump_json().encode()).hexdigest()
            if include_catalog:
                revisions[f"catalog:{year}"] = _catalog_revision(db, season_id)
                revisions["seasons"] = _digest(db, select(*_columns(m.Season)))
            for scope, revision in sorted(revisions.items()):
                changed = _stage(db, scope, revision)
                if changed and scope == "sitemap" and not include_catalog:
                    # A hot timing import added/removed a public entry. Its
                    # season roster should catch up as quickly as its URL;
                    # ordinary lap changes don't need the broader catalog scan.
                    _stage(db, f"catalog:{year}", _catalog_revision(db, season_id))
    except Exception as exc:
        log.warning("public_cache_stage_failed", year=year, error_type=type(exc).__name__)


def _pending(db: Session) -> list[tuple[str, str]]:
    pending = m.IngestCheckpoint.manifest["pending"].as_string()
    return list(db.execute(
        select(m.IngestCheckpoint.scope, pending)
        .where(m.IngestCheckpoint.scope.startswith(PREFIX), pending.is_not(None))
        .order_by(m.IngestCheckpoint.completed_at, m.IngestCheckpoint.scope)
        .limit(BATCH_SIZE)
    ))


def deliver_public_cache() -> None:
    """Send at most one bounded batch, allowing the hourly cron to retry it."""
    target = _target()
    if target is None:
        return
    url, secret = target
    try:
        with SessionLocal() as db:
            retry = db.get(m.IngestCheckpoint, RETRY_SCOPE)
            if retry is not None and _now() < retry.completed_at:
                return
            pending = _pending(db)
            if not pending:
                return
            latest = db.scalar(select(m.Season.year).order_by(m.Season.year.desc()).limit(1))

        # Never hold a database connection while waiting on the frontend.
        status = None
        try:
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {secret}"},
                json={"scopes": [scope.removeprefix(PREFIX) for scope, _ in pending],
                      "latestYear": latest},
                timeout=5.0,
                follow_redirects=False,
            )
            status = response.status_code
        except httpx.HTTPError:
            pass

        with SessionLocal.begin() as db:
            retry = _locked_checkpoint(db, RETRY_SCOPE)
            if status == 204:
                for scope, token in sorted(pending):
                    checkpoint = _locked_checkpoint(db, scope)
                    if checkpoint is not None and checkpoint.manifest.get("pending") == token:
                        checkpoint.manifest = {"revision": checkpoint.manifest["revision"]}
                if retry is not None:
                    db.delete(retry)
                log.info("public_cache_delivered", scopes=len(pending))
            else:
                # A paused deployment or a key not installed yet won't be
                # fixed by hitting the endpoint on every live timing tick.
                if status == 402:
                    delay = timedelta(hours=6)
                elif status in (401, 403, 404):
                    delay = timedelta(hours=1)
                else:
                    delay = timedelta(minutes=5)
                if retry is None:
                    db.add(m.IngestCheckpoint(scope=RETRY_SCOPE, manifest={}, completed_at=_now() + delay))
                else:
                    retry.completed_at = _now() + delay
                log.warning("public_cache_delivery_deferred", status=status, scopes=len(pending))
    except Exception as exc:
        log.warning("public_cache_delivery_failed", error_type=type(exc).__name__)
