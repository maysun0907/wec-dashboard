from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from app import models
from app.db import Base
from app.ingest import fiawec_profiles as p, fiawec_standings
from app.ingest.snapshot import source_snapshot
from app.ingest.wikipedia import _upsert_circuit
from app.data.car_specs import CAR_SPECS

PROFILE = '''<h1><small>Ryō</small> Hirakawa</h1>
<div><span>Nationality</span><div><span class="flag:JP"></span>Japan</div></div>
<div><span>Age</span>1994/03/07 (Age: 32)</div>
<script type="application/ld+json">{"@graph":[{"@type":"Person","name":"Ryō Hirakawa",
"image":"https://www.fiawec.com/uploads/driver.png"}]}</script>'''

NOW = datetime(2026, 12, 1)
SEASON = p.BASE + "/en/season/2026"
RYO = p.BASE + "/en/driver/2026/1"
BERRY = p.BASE + "/en/driver/2026/2"
INDEX = '<a href="/en/driver/2026/1">Ryō Hirakawa</a>'
BERRY_LINK = '<a href="/en/driver/2026/2">Martin Berry</a>'
BERRY_PROFILE = (PROFILE.replace("Ryō", "Martin").replace("Hirakawa", "Berry")
                 .replace("flag:JP", "flag:AU").replace("1994/03/07", "1977/06/09"))


@pytest.fixture
def roster():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            models.Season(id=1, year=2026, championship_name="WEC"),
            models.Team(id=1, name="Toyota"),
            models.RaceClass(id=1, name="HYPERCAR"),
            models.Car(id=1, season_id=1, team_id=1, race_class_id=1, number="8"),
            models.Driver(id=1, name="Ryō Hirakawa", photo_url="existing"),
            models.CarDriver(driver_id=1, car_id=1, season_id=1),
        ])
        db.commit()
    yield engine
    engine.dispose()


def add_berry(db):
    db.add(models.Driver(id=2, name="Martin Berry", nationality="AUS", dob=date(1977, 6, 9), photo_url="portrait"))
    db.add(models.CarDriver(driver_id=2, car_id=1, season_id=1))
    db.commit()


def run(engine, hours=0, *, force=False):
    # Each production cron invocation uses a fresh session.
    with Session(engine, autoflush=False) as db:
        result = p.enrich_driver_profiles(db, 2026, now=NOW + timedelta(hours=hours), force=force)
        db.commit()
        return result


def test_official_profile_fields():
    assert p.parse_profile(PROFILE, "Ryō Hirakawa", date(2026, 10, 13)) == {
        "nationality": "JPN", "dob": date(1994, 3, 7),
        "photo_url": "https://www.fiawec.com/uploads/driver.png",
    }


def test_profile_rejects_another_person():
    with pytest.raises(ValueError, match="identity"):
        p.parse_profile(PROFILE, "Kamui Kobayashi", date(2026, 10, 13))


@pytest.mark.parametrize("bad_date", ["2024/11/07", "2030/01/01", "1900/01/01", "1994/02/31"])
def test_profile_rejects_implausible_birth_dates(bad_date):
    assert "dob" not in p.parse_profile(PROFILE.replace("1994/03/07", bad_date), "Ryō Hirakawa", date(2026, 10, 13))


def test_profile_links_conflicts_and_foreign_sources():
    html = '<a href="/en/driver/2026/1">Philip Hanson</a><a href="https://evil.test/en/driver/2026/2">Phil Hanson</a>'
    assert p.profile_links(html, 2026) == {p.identity("Phil Hanson"): p.BASE + "/en/driver/2026/1"}
    with pytest.raises(ValueError, match="Conflicting"):
        p.profile_links(html + '<a href="/en/driver/2026/2">Phil Hanson</a>', 2026)


def test_profile_rejects_foreign_portrait():
    result = p.parse_profile(PROFILE.replace('www.fiawec.com/uploads/driver.png', 'evil.test/driver.png'), "Ryō Hirakawa", date(2026, 10, 13))
    assert "photo_url" not in result


@pytest.mark.parametrize("metadata", [
    '{"@graph":null}',
    '{"@type":"Person","name":null}',
    '{"@type":"Person","name":"Ryō Hirakawa","image":"https://[invalid"}',
])
def test_bad_portrait_metadata_does_not_discard_verified_fields(metadata):
    html = PROFILE.split("<script")[0] + f'<script type="application/ld+json">{metadata}</script>'
    assert p.parse_profile(html, "Ryō Hirakawa", NOW.date()) == {
        "dob": date(1994, 3, 7), "nationality": "JPN",
    }


def test_angolan_nationality_and_verified_date_corrections():
    assert p.COUNTRIES['AO'] == 'AGO'
    for name, dob in p.DOB_CORRECTIONS.items():
        html = PROFILE.replace('Ryō', name.split()[0]).replace('Hirakawa', ' '.join(name.split()[1:])).replace('1994/03/07', '2024/05/29')
        assert p.parse_profile(html, name, date(2026, 10, 13))['dob'] == dob


def test_missing_link_retries_only_one_driver_without_sliding_the_week(roster, monkeypatch):
    with Session(roster) as db:
        add_berry(db)
    pages = {SEASON: INDEX, RYO: PROFILE, BERRY: BERRY_PROFILE}
    calls = []

    def fetch(url):
        calls.append(url)
        return pages[url]

    monkeypatch.setattr(p, "_fetch", fetch)
    with capture_logs() as logs:
        assert run(roster) == {"profiles_checked": 1, "profiles_updated": 1}
        for hour in (6, 12, 18):
            assert run(roster, hour)["profiles_checked"] == 0
        assert calls == [SEASON, RYO]
        run(roster, 24)
        assert calls == [SEASON, RYO, SEASON]
        assert [entry["event"] for entry in logs] == ["driver_profile_unresolved"]
        with Session(roster) as db:
            checks = db.get(models.IngestCheckpoint, "profiles:2026").manifest["drivers"]
            assert checks["2"]["status"] == "unresolved"
            assert checks["1"]["attempted_at"] == NOW.isoformat()
        pages[SEASON] += BERRY_LINK
        assert run(roster, 48) == {"profiles_checked": 1, "profiles_updated": 0}
        assert calls[-2:] == [SEASON, BERRY]
        assert logs[-1]["event"] == "driver_profile_recovered"
        assert logs[-1]["driver"] == "Martin Berry"
        calls.clear()
        run(roster, 7 * 24)
        assert calls == [SEASON, RYO]
    with Session(roster) as db:
        driver = db.get(models.Driver, 1)
        assert driver.nationality == 'JPN' and driver.dob == date(1994, 3, 7)
        assert driver.photo_url == 'existing'
        assert db.get(models.Driver, 2).photo_url == "portrait"


def test_transient_failure_wrong_person_and_partial_data_keep_valid_fields(roster, monkeypatch):
    with Session(roster) as db:
        db.get(models.Driver, 1).dob = date(1994, 3, 7)
        db.commit()
    responses = iter([httpx.ReadTimeout("offline"), BERRY_PROFILE, PROFILE.replace("Age", "Unknown"), PROFILE])

    def fetch(url):
        if url == SEASON:
            return INDEX
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(p, "_fetch", fetch)
    with capture_logs() as logs:
        run(roster)
        run(roster, 5)
        assert run(roster, 6)["profiles_updated"] == 0
        with Session(roster) as db:
            driver = db.get(models.Driver, 1)
            assert driver.nationality is None and driver.dob == date(1994, 3, 7)
        assert run(roster, 12)["profiles_updated"] == 1
        assert run(roster, 35)["profiles_checked"] == 0
        assert run(roster, 36)["profiles_updated"] == 0
        assert [entry["event"] for entry in logs] == [
            "driver_profile_unavailable", "driver_profile_unavailable",
            "driver_profile_incomplete", "driver_profile_recovered",
        ]
        assert logs[0]["reason"] != logs[1]["reason"]
        assert logs[2]["reason"] == "dob"
    with Session(roster) as db:
        assert db.get(models.Driver, 1).dob == date(1994, 3, 7)


def test_legacy_checkpoint_only_refreshes_new_or_renamed_drivers(roster, monkeypatch):
    with Session(roster) as db:
        db.add(models.IngestCheckpoint(scope="profiles:2026", completed_at=NOW,
                                       manifest={"roster": [1], "checked": 1, "updated": 0}))
        add_berry(db)
    pages = {SEASON: INDEX + BERRY_LINK, BERRY: BERRY_PROFILE}
    monkeypatch.setattr(p, "_fetch", pages.__getitem__)
    assert run(roster, 1)["profiles_checked"] == 1
    assert run(roster, 2)["profiles_checked"] == 0
    pages[RYO] = PROFILE
    assert run(roster, 3, force=True)["profiles_checked"] == 2
    with Session(roster) as db:
        db.get(models.Driver, 1).name = "Ryo Hirakawa"
        db.add(models.Car(id=2, season_id=1, team_id=1, race_class_id=1, number="9", is_guest=True))
        db.get(models.CarDriver, (1, 2)).car_id = 2
        db.commit()
    del pages[BERRY]
    assert run(roster, 4)["profiles_checked"] == 1
    with Session(roster) as db:
        assert list(db.get(models.IngestCheckpoint, "profiles:2026").manifest["drivers"]) == ["1"]


def test_reuse_current_standings_index_only_within_one_refresh(roster, monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, text={SEASON: INDEX, RYO: PROFILE}[url], request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)

    @source_snapshot
    def refresh():
        fiawec_standings.fetch_season_page(2026)
        run(roster)

    refresh()
    assert calls == [SEASON, RYO]
    run(roster, 7 * 24)
    assert calls == [SEASON, RYO, SEASON, RYO]


def test_reject_broken_index_and_rollback_without_poisoning_checkpoint(roster, monkeypatch):
    monkeypatch.setattr(p, "_fetch", lambda _: "<h1>Access denied</h1>")
    with pytest.raises(ValueError, match="No official driver profile links"):
        run(roster)
    monkeypatch.setattr(p, "_fetch", {SEASON: INDEX, RYO: PROFILE}.__getitem__)
    with Session(roster) as db:
        p.enrich_driver_profiles(db, 2026, now=NOW)
        db.rollback()
        assert db.get(models.IngestCheckpoint, "profiles:2026") is None
        assert db.get(models.Driver, 1).nationality is None
    assert run(roster)["profiles_checked"] == 1


@pytest.mark.parametrize("attempted_at", [None, "invalid", "2027-01-01T00:00:00", {}])
def test_bad_timestamps_never_suppress_checks(attempted_at):
    assert p._due({"status": "ok", "attempted_at": attempted_at}, NOW)


def test_timezone_aware_check_uses_utc():
    kst = timezone(timedelta(hours=9))
    local_time = NOW.replace(tzinfo=timezone.utc).astimezone(kst)
    assert not p._due({"status": "ok", "attempted_at": local_time.isoformat()}, NOW)


def test_new_circuit_metadata_repairs_unknowns():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for name, country, length in [('Circuit de Barcelona-Catalunya', 'ESP', 4.657), ('Monza Circuit', 'ITA', 5.793)]:
            db.add(models.Circuit(name=name, country='UNK', length_km=0))
            db.flush()
            row = _upsert_circuit(db, name, "UNK")
            assert (row.country, row.length_km) == (country, length)
    engine.dispose()


def test_verified_missing_car_specs():
    assert CAR_SPECS['genesis-gmr-001']['engine'] == '3.2 L twin-turbo V8 hybrid'
    for slug, year in [('mclaren-720s-gt3-evo-2', 2023), ('mercedes-amg-gt3-evo', 2020), ('lexus-rc-f-gt3', 2017)]:
        assert CAR_SPECS[slug]['year_introduced'] == year
