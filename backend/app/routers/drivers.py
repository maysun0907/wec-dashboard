from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app import models, schemas
from app.db import get_db
from app.career import career_results, career_tallies
from app.race_state import is_classified, completed_race_filter, driver_participated
from app.scoring import class_position_for, points_for, preload_class_positions
from app.season import YearParam, resolve_season
from app.standing_snapshot import latest_snapshot_filter

router = APIRouter(prefix="/drivers", tags=["drivers"])


@router.get("", response_model=list[schemas.DriverEntryOut])
def list_drivers(
    year: int | None = YearParam,
    db: Session = Depends(get_db),
) -> list[schemas.DriverEntryOut]:
    """Driver entries for the selected season, joined with their car/team/class."""
    season = resolve_season(db, year)
    if season is None:
        return []
    rows = (
        db.query(
            models.Driver,
            models.Car,
            models.Team,
            models.Manufacturer,
            models.RaceClass,
            models.CarDriver.rounds,
        )
        .join(models.CarDriver, models.CarDriver.driver_id == models.Driver.id)
        .join(models.Car, models.CarDriver.car_id == models.Car.id)
        .join(models.Team, models.Car.team_id == models.Team.id)
        .outerjoin(models.CarModel, models.Car.car_model_id == models.CarModel.id)
        .outerjoin(
            models.Manufacturer, func.coalesce(models.CarModel.manufacturer_id, models.Team.manufacturer_id) == models.Manufacturer.id
        )
        .join(models.RaceClass, models.Car.race_class_id == models.RaceClass.id)
        .filter(models.Car.season_id == season.id)
        .filter(models.CarDriver.season_id == season.id)
        .order_by(models.Driver.name)
        .all()
    )
    return [
        schemas.DriverEntryOut(
            id=d.id,
            name=d.name,
            nationality=d.nationality,
            car_number=c.number,
            team=t.name,
            manufacturer_logo_url=m.logo_url if m else None,
            photo_url=d.photo_url,
            race_class=rc.name,
            rounds=rounds,
        )
        for d, c, t, m, rc, rounds in rows
    ]


def _driver_career(
    db: Session, driver_id: int
) -> list[schemas.DriverSeasonOut]:
    """One row per (season, car) the driver appeared in. Includes
    championship position + points (from standings_drivers) and per-row
    race / win / podium tallies for that car-season."""
    rows = (
        db.query(
            models.Season,
            models.Car,
            models.Team,
            models.Manufacturer,
            models.RaceClass,
            models.CarDriver.rounds,
        )
        .join(models.CarDriver, models.CarDriver.season_id == models.Season.id)
        .join(models.Car, models.CarDriver.car_id == models.Car.id)
        .join(models.Team, models.Car.team_id == models.Team.id)
        .outerjoin(models.CarModel, models.Car.car_model_id == models.CarModel.id)
        .outerjoin(
            models.Manufacturer,
            func.coalesce(models.CarModel.manufacturer_id, models.Team.manufacturer_id) == models.Manufacturer.id,
        )
        .join(models.RaceClass, models.Car.race_class_id == models.RaceClass.id)
        .filter(models.CarDriver.driver_id == driver_id)
        .filter(models.CarDriver.car_id == models.Car.id)
        .order_by(models.Season.year.desc(), models.Car.number)
        .all()
    )

    out: list[schemas.DriverSeasonOut] = []
    driver = db.get(models.Driver, driver_id)
    standings = {(row.season_id, row.race_class_id): row for row in
                 db.query(models.StandingDriver).filter(
                     models.StandingDriver.driver_id == driver_id,
                     latest_snapshot_filter(models.StandingDriver)).all()}
    results_by_car = career_results(db, [car.id for _, car, *_ in rows])
    for season, car, team, manuf, rc, rounds in rows:
        standing = standings.get((season.id, rc.id))
        result_rows = [sr for sr, ev in results_by_car[car.id] if driver is not None
                       and driver_participated(driver.name, rounds, ev.round, sr.drivers)]
        races, wins, podiums = career_tallies(db, result_rows)
        out.append(
            schemas.DriverSeasonOut(
                year=season.year,
                team=team.name,
                team_id=team.id,
                manufacturer=manuf.name if manuf else None,
                manufacturer_logo_url=manuf.logo_url if manuf else None,
                race_class=rc.name,
                car_number=car.number,
                championship_position=standing.position if standing else None,
                points=standing.points if standing else None,
                races=races,
                wins=wins,
                podiums=podiums,
            )
        )
    return out


def _driver_results(db: Session, driver: models.Driver, season_id: int,
                    cars_by_id: dict[int, models.Car]) -> list[schemas.DriverResultOut]:
    attendance = dict(
        db.query(models.CarDriver.car_id, models.CarDriver.rounds)
        .filter(models.CarDriver.car_id.in_(cars_by_id), models.CarDriver.driver_id == driver.id,
                models.CarDriver.season_id == season_id).all()
    )
    rows = (
        db.query(models.SessionResult, models.Event)
        .join(models.Session, models.SessionResult.session_id == models.Session.id)
        .join(models.Event, models.Session.event_id == models.Event.id)
        .filter(models.SessionResult.car_id.in_(cars_by_id),
                models.Session.type == "RACE", models.Event.season_id == season_id,
                completed_race_filter())
        .order_by(models.Event.round)
        .all()
    )
    rows = [(result, event) for result, event in rows
            if driver_participated(driver.name, attendance[result.car_id], event.round, result.drivers)]
    preload_class_positions(db, (result.session_id for result, _ in rows))
    results = []
    for result, event in rows:
        class_position = class_position_for(
            db, result.session_id, cars_by_id[result.car_id].race_class_id,
            result.position if is_classified(result.status) else 0,
        )
        results.append(schemas.DriverResultOut(
            event_id=event.id, round=event.round, event_name=event.name,
            position=result.position, class_position=class_position,
            points_awarded=points_for(event.name, class_position), laps=result.laps, gap=result.gap,
        ))
    return results


@router.get("/{driver_id}/comparison", response_model=list[schemas.DriverResultOut])
def driver_comparison(
    driver_id: int = Path(ge=1, le=2_147_483_647),
    year: int | None = YearParam,
    race_class: str | None = Query(None, alias="raceClass", max_length=50),
    db: Session = Depends(get_db),
) -> list[schemas.DriverResultOut]:
    """Race results for this season and class, without a career/profile query."""
    driver = db.get(models.Driver, driver_id)
    if driver is None:
        raise HTTPException(status_code=404, detail="Driver not found")
    season = resolve_season(db, year)
    if season is None:
        return []
    cars = (
        db.query(models.Car)
        .join(models.CarDriver, models.Car.id == models.CarDriver.car_id)
        .join(models.RaceClass, models.Car.race_class_id == models.RaceClass.id)
        .filter(models.Car.season_id == season.id, models.CarDriver.season_id == season.id,
                models.CarDriver.driver_id == driver_id)
    )
    if race_class is not None:
        cars = cars.filter(models.RaceClass.name == race_class.upper())
    by_id = {car.id: car for car in cars}
    return _driver_results(db, driver, season.id, by_id) if by_id else []


@router.get("/{driver_id}", response_model=schemas.DriverDetailOut)
def get_driver(
    driver_id: int,
    year: int | None = YearParam,
    db: Session = Depends(get_db),
) -> schemas.DriverDetailOut:
    driver = db.get(models.Driver, driver_id)
    if driver is None:
        raise HTTPException(status_code=404, detail="Driver not found")

    career = _driver_career(db, driver_id)

    season = resolve_season(db, year)
    if season is None:
        return schemas.DriverDetailOut(
            id=driver.id,
            name=driver.name,
            nationality=driver.nationality,
            photo_url=driver.photo_url,
            seasons=career,
        )

    # Current-season car / team / class
    rows = (
        db.query(models.Car, models.Team, models.Manufacturer, models.RaceClass)
        .join(models.CarDriver, models.CarDriver.car_id == models.Car.id)
        .join(models.Team, models.Car.team_id == models.Team.id)
        .outerjoin(models.CarModel, models.Car.car_model_id == models.CarModel.id)
        .outerjoin(
            models.Manufacturer, func.coalesce(models.CarModel.manufacturer_id, models.Team.manufacturer_id) == models.Manufacturer.id
        )
        .join(models.RaceClass, models.Car.race_class_id == models.RaceClass.id)
        .options(joinedload(models.Car.car_model))
        .filter(models.CarDriver.driver_id == driver_id)
        .filter(models.CarDriver.season_id == season.id)
        .filter(models.Car.season_id == season.id)
        .order_by(models.Car.id.desc())
        .all()
    )

    if not rows:
        return schemas.DriverDetailOut(
            id=driver.id,
            name=driver.name,
            nationality=driver.nationality,
            photo_url=driver.photo_url,
            seasons=career,
        )

    car, team, manuf, rc = rows[0]
    cars_by_id = {row[0].id: row[0] for row in rows}

    # Co-drivers in the same car for the same season — keep rounds for each.
    co_driver_rows = (
        db.query(models.CarDriver, models.Driver)
        .join(models.Driver, models.CarDriver.driver_id == models.Driver.id)
        .filter(models.CarDriver.car_id == car.id)
        .filter(models.CarDriver.season_id == season.id)
        .filter(models.Driver.id != driver_id)
        .order_by(models.Driver.name)
        .all()
    )

    standing = (
        db.query(models.StandingDriver)
        .filter(latest_snapshot_filter(models.StandingDriver))
        .filter_by(driver_id=driver_id, season_id=season.id, race_class_id=rc.id)
        .first()
    )

    return schemas.DriverDetailOut(
        id=driver.id,
        name=driver.name,
        nationality=driver.nationality,
        car_number=car.number,
        team=team.name,
        team_id=team.id,
        manufacturer=manuf.name if manuf else None,
        manufacturer_logo_url=manuf.logo_url if manuf else None,
        photo_url=driver.photo_url,
        race_class=rc.name,
        car_model=car.model,
        car_model_slug=car.car_model.slug if car.car_model else None,
        co_drivers=[
            schemas.DriverRef(
                id=d.id, name=d.name, rounds=cd.rounds, photo_url=d.photo_url
            )
            for cd, d in co_driver_rows
        ],
        results=_driver_results(db, driver, season.id, cars_by_id),
        standing=(
            schemas.DriverStandingRef(
                position=standing.position, points=standing.points
            )
            if standing
            else None
        ),
        seasons=career,
    )
