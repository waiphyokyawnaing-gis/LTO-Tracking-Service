from typing import List, Optional
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models.stops import LitDelayOfflineTracking
from app.core.constants import AlertStatus
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone


class TrackingAlertRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_open_alert(self, person_tracked: int) -> Optional[LitDelayOfflineTracking]:
        stmt = select(LitDelayOfflineTracking).where(
            and_(
                LitDelayOfflineTracking.personTracked == person_tracked,
                LitDelayOfflineTracking.status == AlertStatus.OPEN.value,
                LitDelayOfflineTracking.eventType == "OFFLINE"
            )
        )
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def get_all_open_alerts(self) -> List[LitDelayOfflineTracking]:
        stmt = select(LitDelayOfflineTracking).where(
            and_(LitDelayOfflineTracking.status == AlertStatus.OPEN.value,
                 LitDelayOfflineTracking.eventType == "OFFLINE")
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def create_alert(
        self, person_tracked: int, alert_type: str, severity: str, 
        start_time: datetime, duration_sec: int, lat: float, lon: float
    ) -> LitDelayOfflineTracking:
        alert = LitDelayOfflineTracking(
            personTracked=person_tracked,
            alertType=alert_type,
            severity=severity,
            startTime=start_time,
            duration_sec=duration_sec,
            latitude=lat,
            longitude=lon,
            status=AlertStatus.OPEN.value,
            eventType="OFFLINE"
        )
        self.db.add(alert)
        return alert

    async def update_alert(self, alert: LitDelayOfflineTracking, 
                           alert_type: str, 
                           severity: str, 
                           duration_sec: int):
        alert.alertType = alert_type
        alert.severity = severity
        alert.duration_sec = duration_sec
        alert.updatedAt = datetime.now(TIMEZONE).replace(tzinfo=None)

    async def close_alert(self, alert: LitDelayOfflineTracking, 
                          end_time: datetime, 
                          status: str = AlertStatus.CLOSED.value):
        alert.status = status
        alert.endTime = end_time
        alert.duration_sec = int((end_time - alert.start_time).total_seconds())
        alert.updatedAt = datetime.now(TIMEZONE).replace(tzinfo=None)

        