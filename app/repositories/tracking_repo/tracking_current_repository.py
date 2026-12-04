from typing import List, Optional, Dict, Any
from datetime import datetime, time, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from zoneinfo import ZoneInfo
from sqlalchemy import select, delete
from sqlalchemy.dialects.postgresql import insert
from app.models.tracking import TrackingCurrent
from app.schemas.tracking import LocationUpdateSchema
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class TrackingCurrentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all_current(self) -> List[TrackingCurrent]:
        stmt = select(TrackingCurrent)
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def get_by_lto_id(self, lto_id: int) -> Optional[TrackingCurrent]:
        stmt = select(TrackingCurrent).where(TrackingCurrent.personTracked == lto_id)
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def upsert_current(self, lto_id: int, latest: LocationUpdateSchema, latest_metrics: Dict[str, Any]):
        stmt = insert(TrackingCurrent).values(
            personTracked=lto_id,
            currentLatitude=latest.trackingLatitude,
            currentLongitude=latest.trackingLongitude,
            trackingAccuracy=latest.trackingAccuracy,
            trackingHeading=latest.trackingHeading,
            batteryPercentage=latest.batteryPercentage,
            trackingSpeed=latest_metrics["calculated_speed_kmh"],
            location=f"SRID=4326;POINT({latest.trackingLongitude} {latest.trackingLatitude})",
            dtUpdated=latest.dtTracked
        )

        update_stmt = stmt.on_conflict_do_update(
            index_elements=["personTracked"],
            set_={
                "currentLatitude": stmt.excluded.currentLatitude,
                "currentLongitude": stmt.excluded.currentLongitude,
                "trackingAccuracy": stmt.excluded.trackingAccuracy,
                "trackingHeading": stmt.excluded.trackingHeading,
                "batteryPercentage": stmt.excluded.batteryPercentage,
                "trackingSpeed": stmt.excluded.trackingSpeed,
                "location": stmt.excluded.location,
                "dtUpdated": stmt.excluded.dtUpdated,
            },
            where=(stmt.excluded.dtUpdated >= TrackingCurrent.dtUpdated)
        )
        await self.db.execute(update_stmt)

    async def delete_stale_records_before_today(self) -> int:
        """Deletes any tracking_current record whose dtUpdated is older than today's 00:00:00 Myanmar time."""
        today_start = datetime.combine(datetime.now(TIMEZONE).date(), time.min)
        stmt = delete(TrackingCurrent).where(TrackingCurrent.dtUpdated < today_start)
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount or 0