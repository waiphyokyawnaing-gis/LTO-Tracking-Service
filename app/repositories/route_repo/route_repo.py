from datetime import timedelta, time, datetime, date
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.tracking_route import DailyRoute, CurrentRoute


class RouteRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    async def location_on_previous_route(
            self: AsyncSession,
            userId: int,
            DateTime: datetime,
    ) -> DailyRoute | None:

        stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.userId == userId,
                DailyRoute.startTime <= DateTime,
                DailyRoute.endTime >= DateTime
            )
            .order_by(DailyRoute.startTime)
            .limit(1)
        )

        result = await self.db.execute(stmt)

        routes = result.scalars().all()

        return routes[0] if routes else None


    async def get_last_timestamp(
        self,
        userId: int,
        target_date: date
    ) -> datetime:

        start_datetime = datetime.combine(
            target_date,
            time.min
        )

        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(DailyRoute.endTime)
            .where(
                DailyRoute.personTracked == userId,
                DailyRoute.endTime >= start_datetime,
                DailyRoute.endTime < end_datetime,
                # DailyRoute.endTime.is_not(None),
            )
            .order_by(DailyRoute.endTime.desc())
            .limit(1)
        )

        result = await self.db.execute(stmt)

        last_timestamp = result.scalar_one_or_none()

        return last_timestamp if last_timestamp else start_datetime
    

    async def get_daily_route(
        self: AsyncSession,
        personTracked: int,
        planDate: date
    ) -> CurrentRoute | None:

        start_datetime = datetime.combine(planDate, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(CurrentRoute)
            .where(
                CurrentRoute.personTracked == personTracked,
                CurrentRoute.startTime >= start_datetime,
                CurrentRoute.startTime < end_datetime
            )
            .limit(1)
        )

        result = await self.db.execute(stmt)

        return result.scalar_one_or_none()