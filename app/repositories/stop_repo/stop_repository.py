from typing import Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models.stops import Stop
from app.core.constants import StopStatus

class StopRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_open_stop(self, lto_id: int) -> Optional[Stop]:
        stmt = select(Stop).where(
            and_(
                Stop.lto_id == lto_id,
                Stop.status == StopStatus.OPEN.value
            )
        )
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def create_stop(
        self,
        lto_id,
        lat,
        lon,
        start_time,
        end_time,
        duration_sec,
        start_tracking_id,
        end_tracking_id,
    ):
        stop = Stop(
            lto_id=lto_id,
            stop_latitude=lat,
            stop_longitude=lon,
            start_time=start_time,
            end_time=end_time,
            duration_sec=duration_sec,
            start_tracking_id=start_tracking_id,
            end_tracking_id=end_tracking_id,
            status=StopStatus.CLOSED.value,
        )

        self.db.add(stop)

        return stop

    async def update_stop(
        self,
        stop,
        end_time,
        duration_sec,
        end_tracking_id=None,
    ):
        stop.end_time = end_time
        stop.duration_sec = duration_sec

        if end_tracking_id is not None:
            stop.end_tracking_id = end_tracking_id

        return stop

    async def get_stop_by_start_tracking_id(
        self,
        lto_id: int,
        start_tracking_id: int,
    ):
        result = await self.db.execute(
            select(Stop)
            .where(
                Stop.lto_id == lto_id,
                Stop.start_tracking_id == start_tracking_id,
            )
            .limit(1)
        )

        return result.scalar_one_or_none()

    async def close_stop(self, stop: Stop, end_time: datetime):
        stop.status = StopStatus.CLOSED.value
        stop.end_time = end_time
        stop.duration_sec = int((end_time - stop.start_time).total_seconds())
        stop.updated_at = datetime.now(timezone.utc)

    async def get_closed_stop_by_date_range(
        self,
        lto_id: int,
        start_time: datetime,
        end_time: datetime,
    ) -> list[Stop]:
        result = await self.db.execute(
            select(Stop)
            .where(
                Stop.lto_id == lto_id,
                Stop.start_time >= start_time,
                Stop.end_time <= end_time,
                Stop.status == StopStatus.CLOSED.value
            )
            .order_by(Stop.start_time.asc())
        )

        return list(result.scalars().all())