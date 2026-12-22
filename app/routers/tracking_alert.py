from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, date
from zoneinfo import ZoneInfo
from typing import List, Optional

from app.database import get_db
from app.services.stop_detection.tracking_alert_service import TrackingAlertService
from app.schemas.tracking_alert import AlertResponse, OfflineLocationResponse
from app.core.security import verify_api_key
from app.config import settings


router = APIRouter(prefix="/tracking-alert", tags=["5. Tracking Offline/Alert Monitoring API"])


TIMEZONE = ZoneInfo(settings.TIMEZONE)


@router.post("/check", 
             status_code=status.HTTP_200_OK, 
             dependencies=[Depends(verify_api_key)],
             summary="WEB: Check Offline Employees",
             description="""
                        # OFFLINE EMPLOYEE CHECKING API

This API monitors employee tracking activities and identifies field staff who have stopped transmitting GPS tracking data during working hours.

An employee is considered **OFFLINE** when no new tracking data is received for 15 minutes or longer during the designated working hours.

### Primary Purpose

- Minimize GPS tracking data gaps during field operations.
- Improve real-time visibility of field staff tracking activities.
- Enable team leaders to promptly identify and follow up on offline employees.
- Improve tracking data completeness and operational monitoring.

**Offline Detection Threshold:** 15 minutes or longer without receiving new tracking data during working hours.
                       """,
                                    )
async def trigger_offline_check(db: AsyncSession = Depends(get_db)):
    service = TrackingAlertService(db)
    await service.check_offline_ltos()
    return {"status": "success", "message": "Offline check completed"}

@router.post("/close/{personTracked}", 
             status_code=status.HTTP_200_OK,
             dependencies=[Depends(verify_api_key)],
             summary="WEB: Close Active Offline Alerts for Authorized Early Leave",
             description="""
             ### CLOSE OPEN OFFLINE ALERT API

This API closes active offline alerts for field employees who have been officially authorized to end their working hours early due to specific circumstances.

It ensures that offline duration calculations are stopped at the approved end time, preventing unnecessary offline monitoring and avoiding false offline alerts outside the employee's authorized working hours.   
""",)
async def close_open_alert_manually(personTracked: int, db: AsyncSession = Depends(get_db)):
    """Manually force close any OPEN offline alert for a specific LTO."""
    service = TrackingAlertService(db)
    open_alert = await service.alert_repo.get_open_alert(personTracked)
   
    if open_alert:
        await service.alert_repo.close_alert(open_alert, datetime.now(TIMEZONE).replace(tzinfo=None))
        await db.commit()
        return {"status": "success", "message": f"Alert for LTO {personTracked} closed."}
    return {"status": "info", "message": f"No OPEN alert found for LTO {personTracked}."}

@router.get("/open", response_model=List[AlertResponse],
            dependencies=[Depends(verify_api_key)],
            summary="WEB MAP LAYER: Active Offline Employees",
            description="""
                # GET ACTIVE OFFLINE EMPLOYEES API

This API retrieves information about field employees who are currently identified as OFFLINE based on their GPS tracking activities.

It provides details of active offline alerts, including employee tracking ID, alert classification, offline start time, duration, last known geographical location, and alert status.

### Core Information

- Retrieves currently active offline alerts for field employees.
- Identifies employees who have stopped transmitting GPS tracking data.
- Provides the last known GPS coordinates before the employee went offline.
- Displays the offline start time and elapsed offline duration.
- Supports real-time operational monitoring and follow-up by team leaders.

### Alert Status Codes

The `status` field indicates the current state of an offline alert.

| Code | Description | Explanation |
|---|---|---|
| OPN | OPEN | Offline alert is currently active and has not been closed. |
| CLS | CLOSED | Offline alert has been closed. |

### Alert Type Codes

The `alertType` field identifies the duration threshold associated with the offline alert.

| Code | Description | Explanation |
|---|---|---|
| 15M | GPS_OFFLINE_15M | No GPS tracking data received for 15 minutes or longer. |
| 30M | GPS_OFFLINE_30M | No GPS tracking data received for 30 minutes or longer. |
| 60M | GPS_OFFLINE_60M | No GPS tracking data received for 60 minutes or longer. |
| 120M | GPS_OFFLINE_120M | No GPS tracking data received for 120 minutes or longer. |

### Primary Purpose

This API provides team leaders and Litigation Operations with visibility into currently offline field employees, enabling timely follow-up, operational intervention, and improved GPS tracking data continuity.
            """)
async def get_open_alerts(db: AsyncSession = Depends(get_db)):
    """Fetch all active/OPEN alerts across all LTOs."""
    service = TrackingAlertService(db)
    open_alerts = await service.alert_repo.get_all_open_alerts()
    return open_alerts

@router.get(
    "/get_off_locs/{personTracked}/{target_date}",
    response_model=List[OfflineLocationResponse],
    dependencies=[Depends(verify_api_key)],
    summary="WEB MAP LAYER: Get Closed Offline Locations for a Specific Employee",
    description="""
    ### GET CLOSED OFFLINE LOCATIONS FOR A SPECIFIC EMPLOYEE

This API retrieves closed offline tracking alerts for a specific field employee.

It provides offline alert records along with their origin and destination GPS coordinates and generated curved LineString geometries for visualization on the Web Module map.

### Core Information
- Retrieves closed offline tracking alerts for a specified employee.
- Provides origin and destination GPS coordinates for each offline event.
- Returns generated curved LineString geometries connecting the origin and destination locations.
- Supports visualization of offline movement segments on the Web Module map.

### Important Notes
- This is a **read-only endpoint** that retrieves previously generated offline tracking records.
- It does not create, update, or modify offline alert records.
- It does not execute suspicious-client detection or any related analysis.

### Primary Purpose
Enable team leaders and Litigation Operations to review historical offline locations and visualize offline tracking segments on a map for operational monitoring and investigation.
    """,
)
async def get_close_alerts(
    personTracked: int,
    target_date: date,
    db: AsyncSession = Depends(get_db),
):
    service = TrackingAlertService(db)

    closed_alerts = await service._get_offline_point_curve_line(
        personTracked=personTracked,
        target_date=target_date,
    )

    return closed_alerts

