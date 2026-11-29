from datetime import date, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest
from sqlalchemy import create_engine, delete, event
from sqlalchemy.orm import sessionmaker

from app import models as m
from app.db import Base
from app.ingest import public_cache as cache


@pytest.fixture
def store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'public-cache.sqlite'}")

    @event.listens_for(engine, "connect")
    def connect(connection, _):
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def begin(connection):
        connection.exec_driver_sql("BEGIN")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(cache, "SessionLocal", factory)
    monkeypatch.setenv("CACHE_REVALIDATION_URL", "https://frontend.example.test/api/revalidate")
    monkeypatch.setenv("CACHE_REVALIDATION_SECRET", "local-test-value-not-a-production-secret")
    with factory.begin() as db:
        db.add_all([
            m.Season(id=1, year=2024, championship_name="WEC"),
            m.Season(id=2, year=2026, championship_name="WEC"),
            m.Circuit(id=1, name="Spa", country="BEL", length_km=7),
            m.Event(id=42, season_id=1, circuit_id=1, round=1, name="6 Hours of Spa",
                    date_start=date(2024, 5, 11), date_end=date(2024, 5, 11)),
            m.RaceClass(id=1, name="HYPERCAR"),
            m.Driver(id=1, name="Driver"),
            m.Team(id=1, name="Team"),
            m.Car(id=1, season_id=1, team_id=1, race_class_id=1, number="7"),
            m.Session(id=1, event_id=42, type="RACE", result_status="final"),
            m.SessionResult(id=1, session_id=1, car_id=1, position=1, laps=200),
            m.StandingDriver(id=1, season_id=1, driver_id=1, race_class_id=1, position=1, points=25),
        ])
    yield factory
    engine.dispose()


def test_only_published_changes_enqueue_invalidation(store, monkeypatch):
    post = Mock(return_value=httpx.Response(204))
    monkeypatch.setattr(cache.httpx, "post", post)
    with store.begin() as db:
        cache.stage_public_cache(db, 2024, include_catalog=True)
    cache.deliver_public_cache()
    assert post.call_args.kwargs["json"] == {
        "scopes": ["catalog:2024", "event:42", "season:2024", "seasons"], "latestYear": 2026,
    }
    assert post.call_args.kwargs["follow_redirects"] is False
    post.reset_mock()

    with store.begin() as db:
        db.get(m.Session, 1).results_updated_at = datetime(2026, 7, 1)
        db.execute(delete(m.StandingDriver))
        db.add(m.StandingDriver(id=2, season_id=1, driver_id=1, race_class_id=1, position=1, points=25))
        db.execute(delete(m.SessionResult))
        db.add(m.SessionResult(id=2, session_id=1, car_id=1, position=1, laps=200))
        cache.stage_public_cache(db, 2024, include_catalog=True)
    cache.deliver_public_cache()
    post.assert_not_called()

    with store.begin() as db:
        db.get(m.StandingDriver, 2).points = 24
        cache.stage_public_cache(db, 2024, include_catalog=True)
    cache.deliver_public_cache()
    assert post.call_args.kwargs["json"]["scopes"] == ["season:2024"]
    with store.begin() as db:
        db.get(m.SessionResult, 2).position = 2
        cache.stage_public_cache(db, 2024, event_ids={42})
    cache.deliver_public_cache()
    assert set(post.call_args.kwargs["json"]["scopes"]) == {"event:42", "season:2024"}


def test_rolled_back_cache_work_never_sends(store, monkeypatch):
    post = Mock(return_value=httpx.Response(204))
    monkeypatch.setattr(cache.httpx, "post", post)
    with pytest.raises(RuntimeError), store.begin() as db:
        cache.stage_public_cache(db, 2024)
        raise RuntimeError("Reject source snapshot")
    cache.deliver_public_cache()
    post.assert_not_called()


def test_failed_delivery_is_bounded_and_retries_latest_pending_data(store, monkeypatch):
    now = datetime(2026, 11, 30)
    monkeypatch.setattr(cache, "_now", lambda: now)
    post = Mock(side_effect=[httpx.Response(402), httpx.Response(204)])
    monkeypatch.setattr(cache.httpx, "post", post)
    with store.begin() as db:
        cache.stage_public_cache(db, 2024)
    cache.deliver_public_cache()
    with store.begin() as db:
        db.get(m.StandingDriver, 1).position = 2
        cache.stage_public_cache(db, 2024)
    cache.deliver_public_cache()
    assert post.call_count == 1
    now += timedelta(hours=6)
    cache.deliver_public_cache()
    cache.deliver_public_cache()
    assert post.call_count == 2
    with store() as db:
        assert not cache._pending(db)
        assert db.get(m.IngestCheckpoint, cache.RETRY_SCOPE) is None


def test_ack_does_not_remove_a_newer_update(store, monkeypatch):
    with store.begin() as db:
        cache.stage_public_cache(db, 2024)

    def post(*args, **kwargs):
        with store.begin() as db:
            db.get(m.SessionResult, 1).laps = 199
            cache.stage_public_cache(db, 2024)
        return httpx.Response(204)

    monkeypatch.setattr(cache.httpx, "post", post)
    cache.deliver_public_cache()
    with store() as db:
        assert {scope for scope, _ in cache._pending(db)} == {
            "public-cache:event:42", "public-cache:season:2024",
        }


def test_bookkeeping_failure_does_not_reject_sporting_data(store, monkeypatch):
    def fail(*_args):
        raise ValueError("Unavailable checkpoint")

    monkeypatch.setattr(cache, "_locked_checkpoint", fail)
    with store.begin() as db:
        db.get(m.StandingDriver, 1).points = 20
        cache.stage_public_cache(db, 2024)
    with store() as db:
        assert db.get(m.StandingDriver, 1).points == 20
        assert not cache._pending(db)
