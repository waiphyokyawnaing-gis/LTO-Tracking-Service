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
              dependencies=[Depends(verify_api_key)],
              summary="Stop/Delay Detection",
              description="""
                ### Stop / Delay Location Detection API

This API detects and identifies stop or delay locations encountered by field staff while traveling along their field visit routes.

The detection process is automatically executed through a scheduled background task as part of the LTO Tracking Engine.

This API is provided to support **manual execution and recovery** in cases where the scheduled detection process fails, is interrupted, or does not complete successfully.

It ensures that stop and delay location records can be generated or updated on demand, maintaining the consistency and reliability of field activity monitoring.
              """)
async def trigger_stop_detection(db: AsyncSession = Depends(get_db)):
    service = StopDetectionService(db)
    await service.detect_active_stops()
    return {"status": "success", "message": "Stop detection completed"}



@router.get(
    "/{personTracked}_{targetDate}",
    response_model=list[StopResponse],
    dependencies=[Depends(verify_api_key)],
    summary="WEB MAP LAYER: Get Stop/Delay Location For Specific Employee",
    description="""
            ### Get Stop / Delay Locations for a Specific Employee

This API retrieves stop and delay location records for a specific field employee based on their `personTracked` ID and the specified `targetDate`.

It returns the geographical coordinates, start and end timestamps, duration, status, and event type of each detected stop or delay location within the requested date.

**Primary Usage:**
- Used by the Web Module to visualize stop and delay locations along the employee's tracking route.
- Provides location data for rendering stop points as a dedicated map layer.
- Enables users to identify where and when field employees stopped or experienced delays during their field activities.
"""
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