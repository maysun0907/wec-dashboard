from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import models
from app.db import Base
from app.ingest.fiawec_standings import (
    ingest_fiawec_standings,
    parse_published_standings,
)


FIA_STANDINGS_HTML = """
<button>FIA Hypercar World Endurance Manufacturers’ Championship</button>
<div><table>
  <thead><tr><th>Pos.</th><th>Manufacturer</th><th>Total points</th></tr></thead>
  <tbody><tr><td>1</td><td>GENESIS</td><td>6</td></tr></tbody>
</table></div>
<button>FIA Hypercar World Endurance Drivers Championship</button>
<div><table>
  <thead><tr><th>Pos.</th><td>N°</td><th>Drivers</th><th>Total points</th></tr></thead>
  <tbody>
    <tr><td>18</td><td>#17</td><td>
      <a href="/en/driver/2026/1">LUÍS FELIPE DERANI</a>
      <a href="/en/driver/2026/4">ANDRÉ LOTTERER</a>
    </td><td>4</td></tr>
    <tr><td>22</td><td>#19</td><td>
      <a href="/en/driver/2026/2">DANIEL JUNCADELLA</a>
    </td><td>0</td></tr>
  </tbody>
</table></div>
<button>FIA Endurance Trophy for LMGT3 Teams</button>
<div><table>
  <thead><tr><th>Pos.</th><td>N°</td><th>Team</th><th>Total points</th></tr></thead>
  <tbody>
    <tr><td>17</td><td>#54</td><td>VISTA AF CORSE</td><td>0</td></tr>
    <tr><td>18</td><td>#79</td><td>IRON LYNX</td><td>0</td></tr>
  </tbody>
</table></div>
<button>FIA Endurance Trophy for LMGT3 Drivers</button>
<div><table>
  <thead><tr><th>Pos.</th><td>N°</td><th>Drivers</th><th>Total points</th></tr></thead>
  <tbody>
    <tr><td>26</td><td>#54</td><td>
      <a href="/en/driver/2026/3">THOMAS FLOHR</a>
    </td><td>0</td></tr>
  </tbody>
</table></div>
"""


def _db() -> tuple[Session, models.Season, models.Event]:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)

    season = models.Season(year=2026, championship_name="FIA WEC")
    hypercar = models.RaceClass(name="HYPERCAR")
    lmgt3 = models.RaceClass(name="LMGT3")
    circuit = models.Circuit(
        name="Interlagos Circuit",
        country="BRA",
        length_km=4.309,
    )
    genesis = models.Manufacturer(name="Genesis")
    ferrari = models.Manufacturer(name="Ferrari")
    db.add_all([season, hypercar, lmgt3, circuit, genesis, ferrari])
    db.flush()

    event = models.Event(
        season_id=season.id,
        circuit_id=circuit.id,
        round=4,
        name="6 Hours of São Paulo",
        date_start=date(2026, 7, 10),
        date_end=date(2026, 7, 12),
    )
    genesis_team = models.Team(
        name="Genesis Magma Racing",
        manufacturer_id=genesis.id,
    )
    vista = models.Team(name="Vista AF Corse", manufacturer_id=ferrari.id)
    iron_lynx = models.Team(name="Iron Lynx", manufacturer_id=ferrari.id)
    db.add_all([event, genesis_team, vista, iron_lynx])
    db.flush()

    cars = [
        models.Car(
            season_id=season.id,
            team_id=genesis_team.id,
            race_class_id=hypercar.id,
            number="17",
        ),
        models.Car(
            season_id=season.id,
            team_id=genesis_team.id,
            race_class_id=hypercar.id,
            number="19",
        ),
        models.Car(
            season_id=season.id,
            team_id=vista.id,
            race_class_id=lmgt3.id,
            number="54",
        ),
        models.Car(
            season_id=season.id,
            team_id=iron_lynx.id,
            race_class_id=lmgt3.id,
            number="79",
        ),
    ]
    drivers = [
        models.Driver(name="Pipo Derani"),
        models.Driver(name="André Lotterer"),
        models.Driver(name="Daniel Juncadella"),
        models.Driver(name="Thomas Flohr"),
    ]
    db.add_all(cars + drivers)
    db.flush()
    db.add_all(
        [
            models.CarDriver(
                car_id=cars[0].id,
                driver_id=drivers[0].id,
                season_id=season.id,
            ),
            models.CarDriver(
                car_id=cars[1].id,
                driver_id=drivers[2].id,
                season_id=season.id,
            ),
            models.CarDriver(
                car_id=cars[2].id,
                driver_id=drivers[3].id,
                season_id=season.id,
            ),
            models.CarDriver(
                car_id=cars[0].id,
                driver_id=drivers[1].id,
                season_id=season.id,
            ),
        ]
    )
    db.commit()
    return db, season, event


def test_parses_all_modern_championship_tables_and_zero_points() -> None:
    rows = parse_published_standings(FIA_STANDINGS_HTML)

    assert len(rows) == 7
    assert {(row["kind"], row["race_class"]) for row in rows} == {
        ("drivers", "HYPERCAR"),
        ("manufacturers", "HYPERCAR"),
        ("drivers", "LMGT3"),
        ("teams", "LMGT3"),
    }
    assert len([row for row in rows if row["points"] == 0]) == 4


def test_event_only_guests_do_not_change_required_championship_coverage():
    db, season, event = _db()
    cls = db.query(models.RaceClass).filter_by(name="LMGT3").one()
    team = db.query(models.Team).first()
    car = models.Car(season_id=season.id, team_id=team.id, race_class_id=cls.id,
                     number="59", is_guest=True)
    driver = models.Driver(name="Guest Driver")
    db.add_all([car, driver]); db.flush()
    db.add(models.CarDriver(car_id=car.id, driver_id=driver.id, season_id=season.id, rounds="3"))
    db.commit()
    counts = ingest_fiawec_standings(db, season.id, 2026, event.id, html=FIA_STANDINGS_HTML)
    assert counts == {"drivers": 4, "manufacturers": 1, "teams": 2}


def test_official_penalty_can_reduce_points_below_zero():
    from app.ingest.fiawec_standings import _parse_points
    assert _parse_points("−5") == -5
    assert _parse_points("-2.5") == -2.5
    with pytest.raises(ValueError):
        _parse_points("NaN")


def test_revised_official_table_replaces_total_and_records_history():
    db, season, event = _db()
    try:
        ingest_fiawec_standings(db, season.id, 2026, event.id, html=FIA_STANDINGS_HTML)
        db.commit()
        revised = FIA_STANDINGS_HTML.replace("</td><td>4</td>", "</td><td>-5</td>")
        ingest_fiawec_standings(db, season.id, 2026, event.id, html=revised)
        db.commit()
        assert db.query(models.StandingDriver).filter_by(points=-5).count() == 2
        assert db.query(models.SourceRevision).count() == 2
    finally:
        db.close()


def test_ingest_resolves_official_driver_alias_and_car_number_teams() -> None:
    db, season, event = _db()
    try:
        counts = ingest_fiawec_standings(
            db,
            season.id,
            2026,
            event.id,
            html=FIA_STANDINGS_HTML,
        )

        assert counts == {"drivers": 4, "manufacturers": 1, "teams": 2}
        derani = (
            db.query(models.StandingDriver)
            .join(models.Driver)
            .filter(models.Driver.name == "Pipo Derani")
            .one()
        )
        assert derani.points == 4
        assert [
            (row.car_number, row.points)
            for row in db.query(models.StandingTeam)
            .order_by(models.StandingTeam.position)
            .all()
        ] == [("54", 0), ("79", 0)]
    finally:
        db.close()


def test_parser_rejects_a_partial_official_response() -> None:
    partial = FIA_STANDINGS_HTML.replace(
        "FIA Endurance Trophy for LMGT3 Drivers",
        "Unrelated table",
    )
    with pytest.raises(ValueError, match="missing FIA WEC standings tables"):
        parse_published_standings(partial)


def _monza_lmgt3_html():
    other_tables = FIA_STANDINGS_HTML.split("<button>FIA Endurance Trophy for LMGT3 Drivers")[0]
    return other_tables + """
    <button>FIA Endurance Trophy for LMGT3 Drivers</button>
    <table>
      <thead><tr><th>Pos.</th><th>Man.</th><th>N°</th><th>Drivers</th>
        <th></th><th></th><th></th><th></th><th></th><th></th><th></th>
        <th>Race pts</th><th>Total points</th></tr></thead>
      <tbody>
        <tr><td>17</td><td><div></div></td><td></td><td></td>
          <td>0</td><td>1</td><td>0</td><td>8</td><td>8</td><td>0</td><td>8</td><td>6</td><td>31</td></tr>
        <tr><td>17</td><td></td><td>#61</td><td>
          <a href="/en/driver/2026/157">MAXIME MARTIN</a>
          <a href="/en/driver/2026/9873">RUI ANDRADE</a>
        </td><td>0</td><td>1</td><td>0</td><td>8</td><td>8</td><td>0</td><td>8</td><td>6</td><td>31</td></tr>
      </tbody>
    </table>
    """


def test_recovers_verified_monza_driver_without_creating_an_entry():
    from app.ingest.fiawec_standings import MONZA_LMGT3_FINAL

    html = _monza_lmgt3_html()
    db, season, event = _db()
    try:
        with pytest.raises(ValueError, match="missing car number"):
            ingest_fiawec_standings(db, season.id, 2026, event.id, html=html)

        car = db.query(models.Car).filter_by(number="54").one()
        car.number = "61"
        db.query(models.Driver).filter_by(name="Thomas Flohr").one().name = "Martin Berry"
        peers = [models.Driver(name=name) for name in ("Maxime Martin", "Rui Andrade")]
        db.add_all(peers)
        db.flush()
        db.add_all(models.CarDriver(car_id=car.id, season_id=season.id, driver_id=driver.id) for driver in peers)
        event.round, event.name = 8, "6 Hours of Monza"
        db.flush()
        html = html.replace("#54", "#61")
        counts = ingest_fiawec_standings(db, season.id, 2026, event.id, html=html)
        assert counts == {"drivers": 6, "manufacturers": 1, "teams": 2}
        driver = db.query(models.Driver).filter_by(name="Martin Berry").one()
        standing = db.query(models.StandingDriver).filter_by(driver_id=driver.id).one()
        assert (standing.car_id, standing.position, standing.points) == (car.id, 17, 31)
        assert db.query(models.CarDriver).filter_by(car_id=car.id).count() == 3
        assert MONZA_LMGT3_FINAL in db.query(models.SourceRevision).one().payload_json
    finally:
        db.close()


@pytest.mark.parametrize(("before", "after"), [
    ("<td>6</td><td>31</td>", "<td>5</td><td>30</td>"),
    ("<td>17</td>", "<td>18</td>"),
    ("RUI ANDRADE", "UNRELATED DRIVER"),
    ("#61", "#79"),
])
def test_repair_does_not_guess_when_the_source_changes(before, after):
    with pytest.raises(ValueError, match="missing car number|verified repair"):
        parse_published_standings(_monza_lmgt3_html().replace(before, after), repair_monza_lmgt3=True)


def test_substitute_standings_resolve_name_across_car_numbers():
    db, season, event = _db()
    try:
        driver = db.query(models.Driver).filter_by(name="Daniel Juncadella").one()
        driver.name = "Ricky Taylor"
        db.commit()
        html = FIA_STANDINGS_HTML.replace("#19", "#101").replace(
            "DANIEL JUNCADELLA", "RICKY TAYLOR")
        counts = ingest_fiawec_standings(db, season.id, 2026, event.id, html=html)
        assert counts["drivers"] == 4
        assert db.query(models.StandingDriver).filter_by(driver_id=driver.id).one().points == 0
        # Resolving standings must not rewrite the driver's actual entry.
        assert db.query(models.CarDriver).filter_by(driver_id=driver.id).one().car.number == "19"
    finally:
        db.close()


def test_cross_car_resolution_requires_unique_full_name():
    from app.ingest.fiawec_standings import _resolve_driver
    ricky = models.Driver(id=1, name="Ricky Taylor")
    jordan = models.Driver(id=2, name="Jordan Taylor")
    assert _resolve_driver("RICKY TAYLOR", [jordan], "HYPERCAR", "101", [ricky, jordan]) is ricky
    with pytest.raises(ValueError, match="cannot resolve"):
        _resolve_driver("R. TAYLOR", [], "HYPERCAR", "101", [ricky])
    with pytest.raises(ValueError, match="ambiguous"):
        _resolve_driver("RICKY TAYLOR", [], "HYPERCAR", "101",
                        [ricky, models.Driver(id=3, name="Ricky Taylor")])


def test_cross_class_driver_cannot_fill_missing_standing():
    db, season, event = _db()
    try:
        html = FIA_STANDINGS_HTML.replace("#19", "#101").replace(
            "DANIEL JUNCADELLA", "THOMAS FLOHR")
        with pytest.raises(ValueError, match="cannot resolve HYPERCAR"):
            ingest_fiawec_standings(db, season.id, 2026, event.id, html=html)
    finally:
        db.close()


def test_ingest_rejects_one_missing_driver_link_from_a_crew() -> None:
    db, season, event = _db()
    try:
        partial = FIA_STANDINGS_HTML.replace(
            '<a href="/en/driver/2026/4">ANDRÉ LOTTERER</a>',
            "ANDRÉ LOTTERER",
        )
        with pytest.raises(
            ValueError,
            match="driver standings do not match the completed-round roster",
        ):
            ingest_fiawec_standings(
                db,
                season.id,
                2026,
                event.id,
                html=partial,
            )
    finally:
        db.close()


def test_ingest_rejects_manufacturer_not_on_the_hypercar_grid() -> None:
    db, season, event = _db()
    try:
        wrong_manufacturer = FIA_STANDINGS_HTML.replace(
            "<td>GENESIS</td>",
            "<td>FERRARI</td>",
        )
        with pytest.raises(
            ValueError,
            match="manufacturer standings do not match the season grid",
        ):
            ingest_fiawec_standings(
                db,
                season.id,
                2026,
                event.id,
                html=wrong_manufacturer,
            )
    finally:
        db.close()


def test_ingest_rejects_duplicate_team_car_and_missing_grid_car() -> None:
    db, season, event = _db()
    try:
        wrong_cars = FIA_STANDINGS_HTML.replace(
            "<td>#79</td><td>IRON LYNX</td>",
            "<td>#54</td><td>IRON LYNX</td>",
        )
        with pytest.raises(
            ValueError,
            match="team standings cars do not match the season grid",
        ):
            ingest_fiawec_standings(
                db,
                season.id,
                2026,
                event.id,
                html=wrong_cars,
            )
    finally:
        db.close()


@pytest.mark.parametrize("existing_driver", [False, True])
def test_verified_published_replacement_does_not_rewrite_attendance(monkeypatch, existing_driver):
    from app.ingest import fiawec_standings as f
    from app.routers.standings import driver_standings
    db, season, event = _db()
    try:
        if existing_driver:
            db.add(models.Driver(name="Christian Ried"))
            db.commit()
        html = FIA_STANDINGS_HTML.replace("THOMAS FLOHR", "CHRISTIAN RIED")
        calls = []
        monkeypatch.setattr(f, "fetch_text", lambda url, **kw: calls.append(url) or "<h1>Christian Ried</h1>")
        for _ in range(2):
            counts = ingest_fiawec_standings(db, season.id, 2026, event.id, html=html)
            db.commit()
            assert counts["drivers"] == 4
        driver = db.query(models.Driver).filter_by(name="Christian Ried").one()
        standing = db.query(models.StandingDriver).filter_by(driver_id=driver.id).one()
        assert standing.car_id == db.query(models.Car).filter_by(number="54").one().id
        assert db.query(models.CarDriver).filter_by(driver_id=driver.id).count() == 0
        flohr = db.query(models.Driver).filter_by(name="Thomas Flohr").one()
        assert db.query(models.CarDriver).filter_by(driver_id=flohr.id).count() == 1
        assert db.query(models.StandingDriver).filter_by(driver_id=flohr.id).count() == 0
        result = next(r for r in driver_standings(race_class=None, year=2026, db=db)
                      if r.driver_id == driver.id)
        assert result.team == "Vista AF Corse"
        assert calls == ["https://www.fiawec.com/en/driver/2026/3"] * 2
    finally:
        db.close()


def test_published_replacement_requires_matching_official_profile(monkeypatch):
    from app.ingest import fiawec_standings as f
    db, season, event = _db()
    try:
        ingest_fiawec_standings(db, season.id, 2026, event.id, html=FIA_STANDINGS_HTML)
        db.commit()
        monkeypatch.setattr(f, "fetch_text", lambda *a, **kw: "<h1>Unrelated Driver</h1>")
        with pytest.raises(ValueError, match="identity"):
            ingest_fiawec_standings(db, season.id, 2026, event.id,
                                   html=FIA_STANDINGS_HTML.replace("THOMAS FLOHR", "CHRISTIAN RIED"))
        db.rollback()
        assert db.query(models.StandingDriver).count() == 4
        assert db.query(models.Driver).filter_by(name="Christian Ried").count() == 0
    finally:
        db.close()
