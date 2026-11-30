"""Public URL membership, shared by sitemap reads and change detection."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m, schemas
from app.standing_snapshot import latest_snapshot_filter


def sitemap_inventory(db: Session) -> schemas.SitemapInventory:
    seasons = {
        sid: schemas.SitemapSeason(year=year, events=[], cars=[])
        for sid, year in db.execute(select(m.Season.id, m.Season.year).order_by(m.Season.year.desc()))
    }
    latest = next(iter(seasons), None)
    if latest is None:
        return schemas.SitemapInventory(seasons=[], drivers=[], teams=[], circuits=[], manufacturers=[])

    circuits: set[int] = set()
    for sid, eid, circuit in db.execute(
        select(m.Event.season_id, m.Event.id, m.Event.circuit_id).order_by(m.Event.id)
    ):
        seasons[sid].events.append(eid)
        if sid == latest:
            circuits.add(circuit)
    for sid, slug in db.execute(
        select(m.Car.season_id, m.CarModel.slug).join(m.CarModel, m.Car.car_model_id == m.CarModel.id)
        .distinct().order_by(m.CarModel.slug)
    ):
        seasons[sid].cars.append(slug)

    drivers = list(db.scalars(
        select(m.CarDriver.driver_id).join(m.Car, m.CarDriver.car_id == m.Car.id)
        .where(m.CarDriver.season_id == latest, m.Car.season_id == latest)
        .distinct().order_by(m.CarDriver.driver_id)
    ))
    teams = list(db.scalars(select(m.Car.team_id).where(m.Car.season_id == latest)
                            .distinct().order_by(m.Car.team_id)))
    sm = m.StandingManufacturer
    manufacturers = list(db.scalars(
        select(sm.manufacturer_id).where(sm.season_id == latest, sm.race_class.has(name="HYPERCAR"),
                                         latest_snapshot_filter(sm))
        .distinct().order_by(sm.manufacturer_id)
    ))
    return schemas.SitemapInventory(seasons=list(seasons.values()), drivers=drivers, teams=teams,
                                   circuits=sorted(circuits), manufacturers=manufacturers)
