from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models, schemas
from app.db import get_db
from app.sitemap import sitemap_inventory

router = APIRouter(prefix="/seasons", tags=["seasons"])


@router.get("/profiles")
def profile_years(db: Session = Depends(get_db)) -> dict[str, dict[int, list[int]]]:
    """A small dependency index, not the latest-season sitemap roster."""
    result = {"drivers": {}, "teams": {}, "circuits": {}, "manufacturers": {}}
    for key, column, model in (
        ("drivers", models.CarDriver.driver_id, models.CarDriver),
        ("teams", models.Car.team_id, models.Car),
        ("circuits", models.Event.circuit_id, models.Event),
    ):
        rows = (db.query(column, models.Season.year)
                .join(models.Season, model.season_id == models.Season.id)
                .distinct().order_by(column, models.Season.year))
        for entity_id, year in rows:
            result[key].setdefault(entity_id, []).append(year)
    manufacturer = func.coalesce(models.CarModel.manufacturer_id, models.Team.manufacturer_id)
    rows = (db.query(manufacturer, models.Season.year).select_from(models.Car)
            .join(models.Season, models.Car.season_id == models.Season.id)
            .join(models.Team, models.Car.team_id == models.Team.id)
            .outerjoin(models.CarModel, models.Car.car_model_id == models.CarModel.id)
            .filter(manufacturer.is_not(None)).distinct().order_by(manufacturer, models.Season.year))
    for entity_id, year in rows:
        result["manufacturers"].setdefault(entity_id, []).append(year)
    return result


@router.get("/sitemap", response_model=schemas.SitemapInventory)
def discovery(db: Session = Depends(get_db)) -> schemas.SitemapInventory:
    return sitemap_inventory(db)


@router.get("", response_model=list[schemas.SeasonOut])
def list_seasons(db: Session = Depends(get_db)) -> list[schemas.SeasonOut]:
    """Return every ingested season, newest first. The frontend uses this
    to populate the season switcher."""
    rows = (
        db.query(models.Season).order_by(models.Season.year.desc()).all()
    )
    return [
        schemas.SeasonOut(
            id=s.id, year=s.year, championship_name=s.championship_name
        )
        for s in rows
    ]
