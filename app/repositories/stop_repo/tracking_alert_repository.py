from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models.tracking_alert import TrackingAlert
from app.core.constants import AlertStatus

class TrackingAlertRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_open_alert(self, lto_id: int) -> Optional[TrackingAlert]:
        stmt = select(TrackingAlert).where(
            and_(
                TrackingAlert.lto_id == lto_id,
                TrackingAlert.status == AlertStatus.OPEN.value
            )
        )
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def get_all_open_alerts(self) -> List[TrackingAlert]:
        stmt = select(TrackingAlert).where(TrackingAlert.status == AlertStatus.OPEN.value)
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def create_alert(
        self, lto_id: int, alert_type: str, severity: str, 
        start_time: datetime, duration_sec: int, lat: float, lon: float
    ) -> TrackingAlert:
        alert = TrackingAlert(
            lto_id=lto_id,
            alert_type=alert_type,
            severity=severity,
            start_time=start_time,
            duration_sec=duration_sec,
            tracking_latitude=lat,
            tracking_longitude=lon,
            status=AlertStatus.OPEN.value
        )
        self.db.add(alert)
        return alert

    async def update_alert(self, alert: TrackingAlert, alert_type: str, severity: str, duration_sec: int):
        alert.alert_type = alert_type
        alert.severity = severity
        alert.duration_sec = duration_sec
        alert.updated_at = datetime.now(timezone.utc)

    async def close_alert(self, alert: TrackingAlert, end_time: datetime, status: str = AlertStatus.CLOSED.value):
        alert.status = status
        alert.end_time = end_time
        alert.duration_sec = int((end_time - alert.start_time).total_seconds())
        alert.updated_at = datetime.now(timezone.utc)