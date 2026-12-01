from typing import List, Optional
from datetime import datetime, time, timedelta, timezone, date
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import Date, select, desc, and_, func
from app.models.tracking import TrackingHistory
from app.repositories.route_repo.route_repo import RouteRepository


class TrackingRepository:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.route_repo = RouteRepository(self.db)

    async def get_last_tracking(self, lto_id: int) -> Optional[TrackingHistory]:
        stmt = (
            select(TrackingHistory)
            .where(TrackingHistory.lto_id == lto_id)
            .order_by(desc(TrackingHistory.recorded_at))
            .limit(1)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_tracking_history(
        self,
        lto_id: int,
        start_time: datetime,
        end_time: datetime,
    ) -> list[TrackingHistory]:

        result = await self.db.execute(
            select(TrackingHistory)
            .where(
                TrackingHistory.lto_id == lto_id,
                TrackingHistory.recorded_at >= start_time,
                TrackingHistory.recorded_at <= end_time,
            )
            .order_by(
                TrackingHistory.recorded_at.asc()
            )
        )

        return list(result.scalars().all())

    async def get_today_histories(self) -> List[TrackingHistory]:
        """
        Fetch the latest TrackingHistory record for each LTO
        recorded during the current Myanmar day.
        """

        myanmar_tz = ZoneInfo("Asia/Yangon")
        now_myanmar = datetime.now(myanmar_tz)

        # Start and end of the current Myanmar day
        start_myanmar = datetime.combine(
            now_myanmar.date(),
            time.min,
            tzinfo=myanmar_tz,
        )

        end_myanmar = start_myanmar + timedelta(days=1)

        # Convert Myanmar day boundaries to UTC
        start_utc = start_myanmar.astimezone(timezone.utc)
        end_utc = end_myanmar.astimezone(timezone.utc)

        # Find the latest recorded_at for each LTO within today
        subq = (
            select(
                TrackingHistory.lto_id,
                func.max(
                    TrackingHistory.recorded_at
                ).label("max_recorded_at"),
            )
            .where(
                TrackingHistory.recorded_at >= start_utc,
                TrackingHistory.recorded_at < end_utc,
            )
            .group_by(TrackingHistory.lto_id)
            .subquery()
        )

        # Retrieve the complete latest record for each LTO
        stmt = (
            select(TrackingHistory)
            .join(
                subq,
                and_(
                    TrackingHistory.lto_id == subq.c.lto_id,
                    TrackingHistory.recorded_at
                    == subq.c.max_recorded_at,
                ),
            )
        )

        res = await self.db.execute(stmt)

        return list(res.scalars().all())

    async def get_latest_histories(self) -> List[TrackingHistory]:
        """Fetches the most recent TrackingHistory record for each lto_id."""
        
        # 1. Subquery to find the latest recorded_at for each lto_id
        subq = (
            select(
                TrackingHistory.lto_id,
                func.max(TrackingHistory.recorded_at).label("max_recorded_at")
            )
            .group_by(TrackingHistory.lto_id)
            .subquery()
        )

        # 2. Join back to the main table to get the full record
        stmt = (
            select(TrackingHistory)
            .join(
                subq,
                and_(
                    TrackingHistory.lto_id == subq.c.lto_id,
                    TrackingHistory.recorded_at == subq.c.max_recorded_at
                )
            )
        )
        
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def get_histories_by_day(
        db: AsyncSession,
        lto_id: int,
        recorded_at: datetime,
    ) -> list[TrackingHistory]:

        tracking_date = recorded_at.date()

        result = await db.execute(
            select(TrackingHistory)
            .where(
                TrackingHistory.lto_id == lto_id,
                TrackingHistory.dt_tracked == tracking_date,
            )
            .order_by(TrackingHistory.recorded_at.asc())
        )

        return result.scalars().all()

    async def get_previous_tracking_history(
        self,
        lto_id: int,
        before_time,
    ):
        """
        Get exactly one tracking point immediately before before_time.

        Used to obtain the stop anchor when the first STR point
        occurs at the beginning of the current Myanmar day.
        """

        stmt = (
            select(TrackingHistory)
            .where(
                TrackingHistory.lto_id == lto_id,
                TrackingHistory.recorded_at < before_time,
            )
            .order_by(
                TrackingHistory.recorded_at.desc()
            )
            .limit(1)
        )

        result = await self.db.execute(stmt)

        return result.scalar_one_or_none()

### GET DAILY TRACKING ####

    async def get_daily_tracking_history(
            self,
            personTracked: int,
            planDate: Date
        ) -> list[TrackingHistory]:

            start_datetime = datetime.combine(planDate, time.min)
            end_datetime = start_datetime + timedelta(days=1)

            stmt = (
                select(TrackingHistory)
                .where(
                    TrackingHistory.personTracked == personTracked,
                    TrackingHistory.dtTracked >= start_datetime,
                    TrackingHistory.dtTracked < end_datetime,
                )
                .order_by(
                    TrackingHistory.dtTracked.asc(),
                    TrackingHistory.trackingId.asc()
                )
            )

            result = await self.db.execute(stmt)

            return list(result.scalars().all())

    async def get_histories_by_daily_route(
            self,
            personTracked: int,
            target_date: date) -> list[TrackingHistory]:

        start_datetime = await self.route_repo.get_last_timestamp(
            userId = personTracked,
            target_date = target_date
        )

        # No completed route found
        if start_datetime is None:
            return []

        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
                        select(TrackingHistory)
                        .where(
                            TrackingHistory.personTracked == personTracked,
                            TrackingHistory.dtTracked >= start_datetime,
                            TrackingHistory.dtTracked < end_datetime,
                        )
                        .order_by(
                            TrackingHistory.dtTracked.asc()
                        )
                    )
        
        result = await self.db.execute(stmt)
        
        return list(result.scalars().all())

        
    
