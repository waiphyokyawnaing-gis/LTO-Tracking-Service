from datetime import date, datetime
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.security import verify_api_key
from app.database import get_db
from app.schemas.composite_route_data import CompositeRouteData
from app.services.composite_route.composite_route_service import CompositeRouteService
from app.config import settings

router = APIRouter(
    prefix="/tracking-routes",
    tags=["7.Tracking Routes"],
    dependencies=[Depends(verify_api_key)],
)


@router.get(
    "/summary",
    response_model=CompositeRouteData,
)
async def get_employee_current_route_summary(
    personTracked: int,
    planDate: date | None = Query(
        default=None,
        description="Date in YYYY-MM-DD (defaults to today in Asia/Yangon)",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns the daily summary route (CONTINUOUS full-day route plus OFFLINE and JUMP segments)
    with GeoJSON geometries for a tracked employee.
    """
    planDate = planDate or datetime.now(settings.TIMEZONE).date()
    service = CompositeRouteService(db)

    summary = await service.get_composite_route(
        person_tracked=personTracked,
        tracking_date=planDate,
    )

    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No current route found for personTracked={personTracked} on {planDate}",
        )

    return summary