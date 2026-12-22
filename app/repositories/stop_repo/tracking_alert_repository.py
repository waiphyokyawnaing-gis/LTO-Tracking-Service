from typing import List, Optional
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy.orm import aliased
from typing import Any, Dict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models.stops import LitDelayOfflineTracking
from app.core.constants import AlertStatus
from app.config import settings
from app.utils.datetime import get_myanmar_day_range
from app.models.tracking import TrackingHistory

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone


class TrackingAlertRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_open_alert(self, personTracked: int) -> Optional[LitDelayOfflineTracking]:
        stmt = select(LitDelayOfflineTracking).where(
            and_(
                LitDelayOfflineTracking.personTracked == personTracked,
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
        self, personTracked: int,  eventType: str, status: str,
        startTime: datetime, duration_sec: int, lat: float, lon: float,
        alertType: str, suspiciousDetectionStatus: str, suspiciousDetectedAt: datetime,
    ) -> LitDelayOfflineTracking:
        alert = LitDelayOfflineTracking(
            personTracked=personTracked,
            eventType=eventType,
            status=status,            
            startTime=startTime,
            duration_sec=duration_sec,
            latitude=lat,
            longitude=lon,
            alertType=alertType,
            suspiciousDetectionStatus=suspiciousDetectionStatus,
            suspiciousDetectedAt =  suspiciousDetectedAt,     
        )
        self.db.add(alert)
        return alert

    async def update_alert(self, alert: LitDelayOfflineTracking, 
                           alertType: str, 
                           duration_sec: int):
        alert.alertType = alertType
        alert.duration_sec = duration_sec
        alert.updatedAt = datetime.now(TIMEZONE).replace(tzinfo=None)

    async def close_alert(self, alert: LitDelayOfflineTracking, 
                          end_time: datetime, 
                          status: str = AlertStatus.CLOSED.value):

        # if alert.eventType == "OFFLINE":
        alert.status = status
        alert.endTime = end_time
        alert.duration_sec = int((end_time - alert.startTime).total_seconds())
        alert.updatedAt = datetime.now(TIMEZONE).replace(tzinfo=None)
        

    async def get_all_closed_alerts_with_coordinates(
        self,
        personTracked: int,
        target_date: date,
    ) -> List[Dict[str, Any]]:

        # -------------------------------------------------
        # STEP 1: Get Myanmar day range
        # -------------------------------------------------

        start_time, end_time = get_myanmar_day_range(
            target_date=target_date
        )

        # -------------------------------------------------
        # STEP 2: Create TrackingHistory aliases
        # -------------------------------------------------

        OriginTracking = aliased(TrackingHistory)
        DestinationTracking = aliased(TrackingHistory)

        # -------------------------------------------------
        # STEP 3: Build query
        # -------------------------------------------------

        stmt = (
            select(
                LitDelayOfflineTracking,

                OriginTracking.trackingLatitude.label("origin_lat"),
                OriginTracking.trackingLongitude.label("origin_lon"),

                DestinationTracking.trackingLatitude.label("dest_lat"),
                DestinationTracking.trackingLongitude.label("dest_lon"),
            )

            .outerjoin(
                OriginTracking,
                LitDelayOfflineTracking.startTrackingId
                == OriginTracking.trackingId
            )

            .outerjoin(
                DestinationTracking,
                LitDelayOfflineTracking.endTrackingId
                == DestinationTracking.trackingId
            )

            .where(
                and_(
                    LitDelayOfflineTracking.personTracked == personTracked,

                    LitDelayOfflineTracking.endTime >= start_time,
                    LitDelayOfflineTracking.endTime < end_time,

                    LitDelayOfflineTracking.eventType == "OFFLINE",

                    LitDelayOfflineTracking.status
                    == AlertStatus.CLOSED.value,
                )
            )

            .order_by(
                LitDelayOfflineTracking.endTime.asc()
            )
        )

        # -------------------------------------------------
        # STEP 4: Execute query
        # -------------------------------------------------

        result = await self.db.execute(stmt)

        rows = result.all()

        # -------------------------------------------------
        # STEP 5: Prepare response
        # -------------------------------------------------

        records = []

        for row in rows:

            alert = row[0]

            records.append({
                "alert": alert,

                "origin_lat": row.origin_lat,
                "origin_lon": row.origin_lon,

                "dest_lat": row.dest_lat,
                "dest_lon": row.dest_lon,
            })

        return records