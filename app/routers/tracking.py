from fastapi import APIRouter, Depends, Query, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
from typing import List

from app.database import get_db
from app.services.tracking_service.tracking_update import TrackingPointService
from app.schemas.tracking import (
    BatchLocationUpdateSchema, CurrentLocationResponse, 
    HistoryPointResponse, TrackingSummaryResponse
)
from app.services.tracking_service.tracking_service import TrackingService
from app.repositories.tracking_repo.tracking_current_repository import TrackingCurrentRepository
from app.core.security import verify_api_key
from app.models.api_key import ApiKey


router = APIRouter(prefix="/tracking", tags=["1. Tracking API"])

@router.post("/update", status_code=status.HTTP_202_ACCEPTED,
              dependencies=[Depends(verify_api_key)])
async def update_tracking(db: AsyncSession = Depends(get_db), data: BatchLocationUpdateSchema = None ):
    await TrackingPointService.process_location_updates(db, data)
    return {"status": "success", "processed_points": len(data.points)}

@router.get("/current", response_model=List[CurrentLocationResponse],
              dependencies=[Depends(verify_api_key)])
async def get_all_current_locations(db: AsyncSession = Depends(get_db)):
    return await TrackingPointService.get_current_locations(db)

@router.get("/current/{lto_id}", response_model=CurrentLocationResponse,
            dependencies=[Depends(verify_api_key)])
async def get_lto_current_location(lto_id: int, db: AsyncSession = Depends(get_db)):
    loc = await TrackingService.get_current_by_id(db, lto_id)
    if not loc:
        raise HTTPException(status_code=404, detail="LTO location not found")
    return loc

@router.get("/history/{lto_id}", response_model=List[HistoryPointResponse],
            dependencies=[Depends(verify_api_key)])
async def get_tracking_history(
    lto_id: int,
    start_time: datetime = Query(...),
    end_time: datetime = Query(...),
    db: AsyncSession = Depends(get_db)
):
    return await TrackingService.get_history(db, lto_id, start_time, end_time)

# I will summarize the tracking data with the route engine.

# @router.get("/summary/{lto_id}", response_model=TrackingSummaryResponse)
# async def get_tracking_summary(
#     lto_id: int,
#     start_time: datetime = Query(...),
#     end_time: datetime = Query(...),
#     db: AsyncSession = Depends(get_db)
# ):
#     return await TrackingService.get_summary(db, lto_id, start_time, end_time)

@router.delete("/current/cleanup-stale", status_code=status.HTTP_200_OK,
              dependencies=[Depends(verify_api_key)])
async def cleanup_stale_current_locations(db: AsyncSession = Depends(get_db)):
    """Deletes all LTO current locations that were not updated today."""
    repo = TrackingCurrentRepository(db)
    deleted_count = await repo.delete_stale_records_before_today()
    return {
        "status": "success",
        "deleted_records": deleted_count
    }