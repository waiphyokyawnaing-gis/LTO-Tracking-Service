from typing import List, Optional, Dict, Any
from datetime import datetime, time, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.dialects.postgresql import insert
from app.models.tracking import TrackingCurrent
from app.schemas.tracking import LocationUpdateSchema



class TrackingCurrentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all_current(self) -> List[TrackingCurrent]:
        stmt = select(TrackingCurrent)
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def get_by_lto_id(self, lto_id: int) -> Optional[TrackingCurrent]:
        stmt = select(TrackingCurrent).where(TrackingCurrent.lto_id == lto_id)
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def upsert_current(self, lto_id: int, latest: LocationUpdateSchema, latest_metrics: Dict[str, Any]):
        stmt = insert(TrackingCurrent).values(
            lto_id=lto_id,
            tracking_latitude=latest.tracking_latitude,
            tracking_longitude=latest.tracking_longitude,
            accuracy=latest.accuracy,
            calculated_speed_kmh=latest_metrics["calculated_speed_kmh"],
            heading=latest.heading,
            tracking_gap_status=latest_metrics["tracking_gap_status"],
            location=f"SRID=4326;POINT({latest.tracking_longitude} {latest.tracking_latitude})",
            updated_at=latest.recorded_at
        )

        update_stmt = stmt.on_conflict_do_update(
            index_elements=["lto_id"],
            set_={
                "tracking_latitude": stmt.excluded.tracking_latitude,
                "tracking_longitude": stmt.excluded.tracking_longitude,
                "accuracy": stmt.excluded.accuracy,
                "calculated_speed_kmh": stmt.excluded.calculated_speed_kmh,
                "heading": stmt.excluded.heading,
                "tracking_gap_status": stmt.excluded.tracking_gap_status,
                "location": stmt.excluded.location,
                "updated_at": stmt.excluded.updated_at
            },
            where=(stmt.excluded.updated_at >= TrackingCurrent.updated_at)
        )
        await self.db.execute(update_stmt)

    async def delete_stale_records_before_today(self) -> int:
        """Deletes any tracking_current record whose updated_at is older than today's 00:00:00 UTC."""
        today_start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
        stmt = delete(TrackingCurrent).where(TrackingCurrent.updated_at < today_start)
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount