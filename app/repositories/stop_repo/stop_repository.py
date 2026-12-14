from typing import Optional
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models.stops import LitDelayOfflineTracking
from app.core.constants import StopStatus
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class StopRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_open_stop(self, personTracked: int) -> Optional[LitDelayOfflineTracking]:
        stmt = select(LitDelayOfflineTracking).where(
            and_(
                LitDelayOfflineTracking.personTracked == personTracked,
                LitDelayOfflineTracking.status == StopStatus.OPEN.value,
                LitDelayOfflineTracking.eventType == "STOP"
            )
        )
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def create_stop(
        self,
        personTracked: int,
        lat: float,
        lon: float,
        startTime: datetime,
        endTime: datetime,
        duration_sec: int,
        startTrackingId: int,
        endTrackingId: int,
    ):
        stop = LitDelayOfflineTracking(
            personTracked=personTracked,
            latitude=lat,
            longitude=lon,
            startTime=startTime,
            endTime=endTime,
            duration_sec=duration_sec,
            startTrackingId=startTrackingId,
            endTrackingId=endTrackingId,
            status=StopStatus.CLOSED.value,
            eventType="STOP"
        )

        self.db.add(stop)

        return stop

    async def update_stop(
        self,
        stop,
        endTime: datetime,
        duration_sec: int,
        endTrackingId: int = None,
    ):
        stop.endTime = endTime
        stop.duration_sec = duration_sec

        if endTrackingId is not None:
            stop.endTrackingId = endTrackingId

        return stop

    async def get_stop_by_start_tracking_id(
        self,
        personTracked: int,
        start_tracking_id: int,
    ):
        result = await self.db.execute(
            select(LitDelayOfflineTracking)
            .where(
                LitDelayOfflineTracking.personTracked == personTracked,
                LitDelayOfflineTracking.startTrackingId == start_tracking_id,
                LitDelayOfflineTracking.eventType == "STOP"
            )
            .limit(1)
        )

        return result.scalar_one_or_none()

    async def close_stop(self, stop: LitDelayOfflineTracking, end_time: datetime):
        stop.status = StopStatus.CLOSED.value
        stop.endTime = end_time
        stop.duration_sec = int((end_time - stop.startTime).total_seconds())
        stop.updatedAt = datetime.now(TIMEZONE).replace(tzinfo=None)

    async def get_closed_stop_by_date_range(
        self,
        personTracked: int,
        startTime: datetime,
        endTime: datetime,
    ) -> list[LitDelayOfflineTracking]:
        result = await self.db.execute(
            select(LitDelayOfflineTracking)
            .where(
                LitDelayOfflineTracking.personTracked == personTracked,
                LitDelayOfflineTracking.startTime >= startTime,
                LitDelayOfflineTracking.startTime <= endTime,
                LitDelayOfflineTracking.status == StopStatus.CLOSED.value,
                LitDelayOfflineTracking.eventType == "STOP"
            )
            .order_by(LitDelayOfflineTracking.startTime.asc())
        )

        return list(result.scalars().all())