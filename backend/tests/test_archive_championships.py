import importlib.util
import json
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from bs4 import BeautifulSoup
from sqlalchemy import create_engine, text

from app.db import Base
from app.ingest.wikipedia import _find_standings_tables_for, url_for_year


def load_migration(filename):
    path = Path(__file__).resolve().parents[1] / "alembic/versions" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_gt_championship_is_neither_a_prototype_nor_a_single_gt_race_class():
    def table(heading, column):
        return (f"<h3>{heading}</h3><table class='wikitable'><tr><th>Pos.</th><th>{column}</th>"
                f"<th>Points</th></tr></table>")

    html = (table("World Endurance GTE Manufacturers' Championship", "Manufacturer")
            + table("World Endurance Manufacturers' Championship", "Manufacturer")
            + table("World Endurance GTE Drivers' Championship", "Driver")
            + table("GTE Am Drivers' Trophy", "Driver")
            + table("World Endurance LMP Drivers' Championship", "Driver"))
    soup = BeautifulSoup(html, "lxml")
    manufacturers = _find_standings_tables_for(soup, "manufacturers", "LMP1")
    assert list(manufacturers) == ["GTE", "LMP1"]
    assert "GTE" not in manufacturers["LMP1"].find_previous("h3").text
    assert set(_find_standings_tables_for(soup, "drivers", "LMP1")) == {"LMP1", "GTE", "LMGTE_AM"}
    assert "2018–19" in url_for_year(2019) and "2019–20" in url_for_year(2020)
    assert "/2026_" in url_for_year(2026)


@pytest.mark.parametrize("amended", [True, False])
def test_relabel_only_moves_an_entire_unamended_snapshot(monkeypatch, amended):
    migration = load_migration("59d071c1efa6_relabel_verified_gte_standings.py")
    with create_engine("sqlite://").begin() as db:
        Base.metadata.create_all(db)
        db.execute(text("INSERT INTO race_classes (name) VALUES ('HYPERCAR')"))
        db.execute(text("INSERT INTO seasons (year, championship_name) VALUES (2021, 'WEC')"))
        db.execute(text("INSERT INTO manufacturers (name) VALUES ('Ferrari'), ('Porsche')"))
        db.execute(text("""
            INSERT INTO standings_manufacturers (season_id, race_class_id, manufacturer_id, position, points)
            VALUES (1,1,1,1,291), (1,1,2,2,:points)
        """), {"points": 278 if amended else 277})
        query = text("""SELECT sm.id, m.name, sm.position, sm.points, rc.name
            FROM standings_manufacturers sm JOIN manufacturers m ON m.id = sm.manufacturer_id
            JOIN race_classes rc ON rc.id = sm.race_class_id ORDER BY sm.id""")
        before = db.execute(query).all()
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(db)))
        migration.upgrade()
        migration.upgrade()
        after = db.execute(query).all()
        assert [r[:4] for r in before] == [r[:4] for r in after]
        assert {r[-1] for r in after} == ({"HYPERCAR"} if amended else {"GTE"})


@pytest.mark.parametrize("amended", [False, True])
def test_team_repair_validates_and_preserves_original_rows(monkeypatch, amended):
    migration = load_migration("704e18b4d2a5_reconcile_private_team_tables.py")
    with create_engine("sqlite://").begin() as db:
        Base.metadata.create_all(db)
        db.execute(text("INSERT INTO race_classes (name) VALUES ('LMP1')"))
        db.execute(text("INSERT INTO seasons (year, championship_name) VALUES (2014,'WEC')"))
        db.execute(text("INSERT INTO teams (name) VALUES ('Rebellion Racing'), ('Lotus')"))
        db.execute(text("""INSERT INTO standings_teams (season_id,race_class_id,team_id,position,points)
            VALUES (1,1,1,1,204),(1,1,1,2,93),(1,1,2,3,33),(1,1,2,4,18),(1,1,2,5,:last)"""),
            {"last": 16 if amended else 15})
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(db)))
        migration.upgrade()
        migration.upgrade()
        cars = db.execute(text("SELECT car_number FROM standings_teams ORDER BY position")).scalars().all()
        archived = db.execute(text("SELECT payload_json FROM source_revisions")).scalars().all()
        assert cars == ([None] * 5 if amended else ["12", "13", "9"])
        if amended:
            assert not archived
        else:
            assert len(archived) == 1
            assert [(r["id"], r["points"]) for r in json.loads(archived[0])] == list(enumerate([204,93,33,18,15], 1))
