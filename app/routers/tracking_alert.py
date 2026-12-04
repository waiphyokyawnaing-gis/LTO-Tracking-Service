from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import List, Optional

from app.database import get_db
from app.services.stop_detection.tracking_alert_service import TrackingAlertService
from app.schemas.tracking_alert import AlertResponse
from app.core.security import verify_api_key
from app.models.api_key import ApiKey


router = APIRouter(prefix="/tracking-alert", tags=["3. Tracking Alert API"])





@router.post("/check", status_code=status.HTTP_200_OK, dependencies=[Depends(verify_api_key)])
async def trigger_offline_check(db: AsyncSession = Depends(get_db)):
    """
    Manual trigger to execute offline evaluation against tbl_lto_tracking_current.
    Can be used for testing, manual overrides, or background task runners.
    (Respects the 18:00 PM operational cutoff).
    """
    service = TrackingAlertService(db)
    await service.check_offline_ltos()
    return {"status": "success", "message": "Offline check completed"}


@router.get("/open", response_model=List[AlertResponse],
            dependencies=[Depends(verify_api_key)])
async def get_open_alerts(db: AsyncSession = Depends(get_db)):
    """Fetch all active/OPEN alerts across all LTOs."""
    service = TrackingAlertService(db)
    open_alerts = await service.alert_repo.get_all_open_alerts()
    return open_alerts


@router.post("/close/{personTracked}", 
             status_code=status.HTTP_200_OK,
             dependencies=[Depends(verify_api_key)])
async def close_open_alert_manually(personTracked: int, db: AsyncSession = Depends(get_db)):
    """Manually force close any OPEN offline alert for a specific LTO."""
    service = TrackingAlertService(db)
    open_alert = await service.alert_repo.get_open_alert(personTracked)
    MMT = ZoneInfo("Asia/Yangon")
    if open_alert:
        await service.alert_repo.close_alert(open_alert, datetime.now(MMT))
        await db.commit()
        return {"status": "success", "message": f"Alert for LTO {personTracked} closed."}
    return {"status": "info", "message": f"No OPEN alert found for LTO {personTracked}."}