from datetime import date

from fastapi import APIRouter, Depends, Query, status, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.services.stop_detection.stop_detection_service import StopDetectionService
from app.models.stops import LitDelayOfflineTracking
from app.schemas.stops import StopResponse
from app.utils.datetime import get_myanmar_day_range
from app.repositories.stop_repo.stop_repository import StopRepository
from app.core.security import verify_api_key

router = APIRouter(prefix="/stops", tags=["4. Stop Detection API"])


@router.post("/detect", status_code=status.HTTP_200_OK,
              dependencies=[Depends(verify_api_key)])
async def trigger_stop_detection(db: AsyncSession = Depends(get_db)):
    service = StopDetectionService(db)
    await service.detect_active_stops()
    return {"status": "success", "message": "Stop detection completed"}



@router.get(
    "/{personTracked}_{targetDate}",
    response_model=list[StopResponse],
    dependencies=[Depends(verify_api_key)],
)
async def get_stop_by_person_and_date(
    personTracked: int,
    targetDate: date,
    db: AsyncSession = Depends(get_db),
):
    repository = StopRepository(db)

    # Get Myanmar calendar-day boundaries
    day_start, day_end = get_myanmar_day_range(targetDate)

    stops = await repository.get_closed_stop_by_date_range(
        personTracked=personTracked,
        startTime=day_start,
        endTime=day_end,
    )

    if not stops:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No closed stops found for LTO "
                f"{personTracked} on {targetDate}"
            ),
        )

    return [
        StopResponse(
            id=stop.id,
            personTracked=stop.personTracked,
            latitude=stop.latitude,
            longitude=stop.longitude,
            startTime=stop.startTime,
            endTime=stop.endTime,
            duration_sec=stop.duration_sec,
            status=stop.status,
            eventType=stop.eventType,
        )
        for stop in stops
    ]