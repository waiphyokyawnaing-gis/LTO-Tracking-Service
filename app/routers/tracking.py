from fastapi import APIRouter, Depends, Query, HTTPException, status, Path, Request
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, date
from typing import List, Annotated
import logging
from sqlalchemy.exc import SQLAlchemyError

from app.database import get_db
from app.services.tracking_service.tracking_update import TrackingService
from app.schemas.tracking import (
    BatchLocationUpdateSchema, CurrentLocationResponse, 
    HistoryPointResponse, TrackingSummaryResponse
)
from app.repositories.tracking_repo.tracking_current_repository import TrackingCurrentRepository
from app.core.security import verify_api_key
from app.schemas.live_route import LiveRouteResponse, BatchLiveRouteResponse, BatchLiveRouteRequest
from app.services.tracking_service.live_Route import LiveRouteService


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tracking", tags=["1. Tracking API"])

@router.post("/update", status_code=status.HTTP_202_ACCEPTED,
              dependencies=[Depends(verify_api_key)],
              summary = "Tracking Point Monitoring",
              description="""
                ### Tracking Point Monitoring API

Receives GPS tracking data for an LTO staff member and monitors movement behavior by analyzing the distance and time interval between consecutive tracking points.

The API calculates and assigns a `movement_status` to each tracking point based on movement patterns, GPS accuracy, travel distance, and elapsed time.

**Movement Status Codes:**

| Code | Status | Description |
|---|---|---|
| STA | START | Initial tracking point. |
| STR | STATIONARY | Staff member is not moving. |
| WLK | WALKING | Movement at walking speed. |
| URB | URBAN | Movement under typical urban travel conditions. |
| HWY | HIGHWAY | Movement under highway travel conditions. |
| FST | FAST | High-speed movement. |
| GUR | GPS_UNRELIABLE | GPS accuracy is unreliable. |
| GPJ | GPS_JUMP | Abnormal GPS position jump detected. |
| OFL | OFFLINE | Tracking interruption or offline condition detected. |
| URM | UNREASONABLE_MOVEMENT | Movement pattern is considered unreasonable. |

Designed to support real-time LTO staff movement monitoring, GPS data quality assessment, and tracking behavior analysis.
              """)
async def update_tracking(db: AsyncSession = Depends(get_db), data: BatchLocationUpdateSchema = None ):
    service = TrackingService(db)
    await service.process_location_updates(data)
    return {"status": "success", "processed_points": len(data.points)}

@router.get("/current", response_model=List[CurrentLocationResponse],
              dependencies=[Depends(verify_api_key)],
              summary= "Get Latest Locations of All Active Field Staff API",
              description="""
                ### Get Latest Locations of All Active Field Staff API

Retrieves the latest available GPS location and tracking information for each currently active field staff member.

The API returns one latest tracking record per active staff member, including:

- `personTracked`: Unique identifier of the field staff member.
- `currentLatitude` / `currentLongitude`: Latest recorded GPS coordinates.
- `trackingAccuracy`: GPS location accuracy.
- `trackingHeading`: Current movement direction.
- `batteryPercentage`: Device battery level.
- `trackingSpeed`: Latest recorded movement speed.
- `dtTracked`: Timestamp of the latest tracking record.

Designed to provide real-time location visibility of active field staff for operational monitoring and workforce management.
              """)
async def get_all_current_locations(db: AsyncSession = Depends(get_db)):
    return await TrackingService.get_current_locations(db)

@router.get("/current/{personTracked}", response_model=CurrentLocationResponse,
            dependencies=[Depends(verify_api_key)],
            summary="Get Latest Location of Individual Field Staff by PersonTracked",
            description="""
                ### Get Latest Location of Individual Field Staff by PersonTracked API

Retrieves the latest available GPS location and tracking information of a specific active field staff member using their `personTracked` ID during working hours.

The API returns the staff member's most recent tracking record, including:

- `personTracked`: Unique identifier of the field staff member.
- `currentLatitude` / `currentLongitude`: Latest recorded GPS coordinates.
- `trackingAccuracy`: GPS location accuracy.
- `trackingHeading`: Current movement direction.
- `batteryPercentage`: Device battery level.
- `trackingSpeed`: Latest recorded movement speed.
- `dtTracked`: Timestamp of the latest tracking record.

Designed to support individual field staff location monitoring and operational tracking during working hours.
            """)
async def get_lto_current_location(personTracked: int, db: AsyncSession = Depends(get_db)):
    loc = await TrackingService.get_current_by_id(db, personTracked)
    if not loc:
        raise HTTPException(status_code=404, detail="LTO location not found")
    return loc


@router.get(
    "/{personTracked}",
    response_model=LiveRouteResponse,
    dependencies=[Depends(verify_api_key)],
    summary="Get Live Tracking Route For Individual Tracked Employee",
    description="""
    ### Get Live Tracking Route for Individual Tracked Employee API

Retrieves the latest generated tracking route and pending GPS tracking points for a specific field staff member based on `personTracked` and the target `target_date`.

**Route Generation Workflow:**

- The backend automatically generates tracking routes on a 20-minute schedule.
- The API returns the most recently generated route, including route geometry, total distance, actual moving time, average speed, and tracking point count.
- It also returns newly received tracking points merged with the latest generated route.

**Response Components:**

- `summary`: Aggregated distance, duration, average speed, offline alerts, and visit summary.
- `layers`: Map layers including `route`, `tracking_current`, `open_offline`, and `submit_locations`.
    """,
)
async def get_single_live_route(
    personTracked: int = Path(..., gt=0, description="Tracked person/employee ID"),
    target_date: date = Query(..., description="Target date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
):
    service = LiveRouteService(db)
    return await service.get_live_route(
        personTracked=personTracked,
        target_date=target_date,
    )


@router.post(
    "/live-route/batch",
    response_model=BatchLiveRouteResponse,
    dependencies=[Depends(verify_api_key)],
    status_code=status.HTTP_200_OK,
    summary="Get live routes for multiple tracked employees on a target date",
    description="""
    ### Get Live Tracking Routes for Multiple Tracked Employees API

Retrieves the latest generated tracking routes and map layers for multiple field staff members using a list of `personTrackedIds` and the target `target_date`.

**Response Components:**

For each requested field staff member:
- `summary`: Aggregated distance, duration, average speed, offline alerts, and visit summary.
- `layers`: Map layers including `route`, `tracking_current`, `open_offline`, and `submit_locations`.
    """,
)
async def get_batch_live_routes(
    payload: BatchLiveRouteRequest,
    db: AsyncSession = Depends(get_db),
):
    service = LiveRouteService(db)
    return await service.get_batch_live_routes(
        personTrackedIds=payload.personTrackedIds,
        target_date=payload.target_date,
    )

# @router.get("/history/{lto_id}", response_model=List[HistoryPointResponse],
#             dependencies=[Depends(verify_api_key)])
# async def get_tracking_history(
#     lto_id: int,
#     start_time: datetime = Query(...),
#     end_time: datetime = Query(...),
#     db: AsyncSession = Depends(get_db)
# ):
#     return await TrackingService.get_history(db, lto_id, start_time, end_time)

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

