from datetime import date

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas.plan_vs_actual import PlanVsActualResponse
from app.services.plan_vs_actual.plan_vs_actual_service import PlanVsActualService
from app.core.security import verify_api_key

router = APIRouter(prefix="/plan-vs-actual", tags=["10. Plan vs Actual Comparison"])


@router.get(
    "/{person_tracked}",
    response_model=PlanVsActualResponse,
    dependencies=[Depends(verify_api_key)],
    summary="Compare Planned Route vs Actual DailyRoute & Field Visits",
    description="""
Compares an employee's planned stops/segments (`LtoPlanStop`, `LtoPlanRouteSegment`)
against actual `DailyRoute` (CONTINUOUS only) and `FieldVisit` submissions for a given date.

Returns:
- **summary**: KPI counts, compliance rate, distance/time variance, and route overlap ratio (%).
- **visits**: Ordered submission list with `submit_sequence_no`, `plan_sequence_no`, and `is_in_plan`.
- **layers**: GeoJSON MultiLineString layers for `plan_route_geom`, `actual_route_geom`, and `overlap_route_geom`.
    """,
)
async def compare_plan_vs_actual(
    person_tracked: int = Path(..., gt=0, description="Tracked person/employee ID"),
    target_date: date = Query(..., description="Target date (YYYY-MM-DD)"),
    overlap_buffer_m: float = Query(
        30.0,
        ge=5.0,
        le=200.0,
        description="Buffer radius in meters used to calculate route overlap",
    ),
    db: AsyncSession = Depends(get_db),
):
    service = PlanVsActualService(db)
    return await service.compare(
        person_tracked=person_tracked,
        target_date=target_date,
        overlap_buffer_m=overlap_buffer_m,
    )