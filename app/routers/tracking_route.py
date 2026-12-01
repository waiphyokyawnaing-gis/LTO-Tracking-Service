from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_api_key
from app.database import get_db
from app.schemas.tracking_route import CurrentRouteSummaryResponse
from app.services.tracking_service.tracking_route import RouteService
from app.core.security import verify_api_key
from app.models.api_key import ApiKey

router = APIRouter(
    prefix="/tracking-routes",
    tags=["7.Tracking Routes"],
    dependencies=[Depends(verify_api_key)],
)


MYANMAR_TZ = ZoneInfo("Asia/Yangon")


@router.get(
    "/summary",
    response_model=CurrentRouteSummaryResponse,
)
async def get_employee_current_route_summary(
    personTracked: int = Query(..., description="Employee ID being tracked"),
    planDate: date | None = Query(
        default=None,
        description="Date in YYYY-MM-DD (defaults to today in Asia/Yangon)",
    ),
    routePlanId: int | None = Query(
        default=None,
        description="Optional route plan ID filter",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns the daily summary route (CONTINUOUS full-day route plus OFFLINE and JUMP segments)
    with GeoJSON geometries for a tracked employee.
    """
    target_date = planDate or datetime.now(MYANMAR_TZ).date()
    service = RouteService(db)

    summary = await service.get_current_route_summary(
        personTracked=personTracked,
        planDate=target_date,
        routePlanId=routePlanId,
    )

    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No current route found for personTracked={personTracked} on {target_date}",
        )

    return summary