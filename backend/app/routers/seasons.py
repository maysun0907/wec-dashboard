from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import models, schemas
from app.db import get_db
from app.sitemap import sitemap_inventory

router = APIRouter(prefix="/seasons", tags=["seasons"])


@router.get("/profiles")
def profile_years(db: Session = Depends(get_db)) -> dict[str, dict[int, list[int]]]:
    """A small dependency index, not the latest-season sitemap roster."""
    result = {"drivers": {}, "teams": {}}
    for key, column, model in (
        ("drivers", models.CarDriver.driver_id, models.CarDriver),
        ("teams", models.Car.team_id, models.Car),
    ):
        rows = (db.query(column, models.Season.year)
                .join(models.Season, model.season_id == models.Season.id)
                .distinct().order_by(column, models.Season.year))
        for entity_id, year in rows:
            result[key].setdefault(entity_id, []).append(year)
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
