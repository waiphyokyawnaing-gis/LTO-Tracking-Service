from typing import List, Optional
from datetime import datetime, time, timedelta, date
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import Date, select, desc, and_, func
from app.models.tracking import TrackingHistory
from app.models.tracking_route import CurrentRoute
from app.repositories.route_repo.route_repo import RouteRepository
from app.core.runtime_setting import RuntimeSettings
from app.core.constants import TrackingRouteStatus



runtime_settings = RuntimeSettings()

class TrackingRepository:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.route_repo = RouteRepository(self.db)
        self.runtime_settings = RuntimeSettings()

    async def get_last_tracking(self, lto_id: int) -> Optional[TrackingHistory]:
        stmt = (
            select(TrackingHistory)
            .where(TrackingHistory.personTracked == lto_id)
            .order_by(desc(TrackingHistory.dtTracked))
            .limit(1)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_tracking_history(
        self,
        personTracked: int,
        start_time: datetime,
        end_time: datetime,
    ) -> list[TrackingHistory]:

        result = await self.db.execute(
            select(TrackingHistory)
            .where(
                TrackingHistory.personTracked == personTracked,
                TrackingHistory.dtTracked >= start_time,
                TrackingHistory.dtTracked <= end_time,
            )
            .order_by(
                TrackingHistory.dtTracked.asc()
            )
        )

        return list(result.scalars().all())

    async def get_today_histories(self) -> List[TrackingHistory]:
        """
        Fetch the latest TrackingHistory record for each LTO
        recorded during the current Myanmar day.

        Database:
            TIMESTAMP WITHOUT TIME ZONE

        Timezone:
            Asia/Yangon
        """

        # Current Myanmar local date
        today = self.runtime_settings.get_today()

        # Myanmar day boundaries (naive datetime)
        start_myanmar = datetime.combine(
            today,
            time.min,
        )

        end_myanmar = start_myanmar + timedelta(days=1)

        # Find the latest tracking record for each LTO
        subq = (
            select(
                TrackingHistory.personTracked.label("lto_id"),
                func.max(
                    TrackingHistory.dtTracked
                ).label("max_recorded_at"),
            )
            .where(
                TrackingHistory.dtTracked >= start_myanmar,
                TrackingHistory.dtTracked < end_myanmar,
            )
            .group_by(
                TrackingHistory.personTracked
            )
            .subquery()
        )

        # Retrieve complete latest tracking records
        stmt = (
            select(TrackingHistory)
            .join(
                subq,
                and_(
                    TrackingHistory.personTracked == subq.c.lto_id,
                    TrackingHistory.dtTracked == subq.c.max_recorded_at,
                ),
            )
            .order_by(
                TrackingHistory.personTracked.asc()
            )
        )

        result = await self.db.execute(stmt)

        return list(result.scalars().all())

    async def get_latest_histories(self) -> List[TrackingHistory]:
        """Fetches the most recent TrackingHistory record for each lto_id."""
        
        # 1. Subquery to find the latest recorded_at for each lto_id
        subq = (
            select(
                TrackingHistory.personTracked.label("lto_id"),
                func.max(TrackingHistory.dtTracked).label("max_recorded_at")
            )
            .group_by(TrackingHistory.personTracked)
            .subquery()
        )

        # 2. Join back to the main table to get the full record
        stmt = (
            select(TrackingHistory)
            .join(
                subq,
                and_(
                    TrackingHistory.personTracked == subq.c.lto_id,
                    TrackingHistory.dtTracked == subq.c.max_recorded_at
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
                TrackingHistory.personTracked == lto_id,
                TrackingHistory.dtTracked == tracking_date,
            )
            .order_by(TrackingHistory.dtTracked.asc())
        )

        return result.scalars().all()

    async def get_previous_tracking_history(
        self,
        lto_id: int,
        before_time: datetime,
    ):
        """
        Get exactly one tracking point immediately before before_time.

        Used to obtain the stop anchor when the first STR point
        occurs at the beginning of the current Myanmar day.
        """

        stmt = (
            select(TrackingHistory)
            .where(
                TrackingHistory.personTracked == lto_id,
                TrackingHistory.dtTracked < before_time,
            )
            .order_by(
                TrackingHistory.dtTracked.desc()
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
    

    async def _get_route_point_counts(
        self,
        personTracked: int,
        date: date,
    ) -> List[CurrentRoute]:

        start_datetime = datetime.combine(date, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(CurrentRoute)
            .where(
                CurrentRoute.personTracked == personTracked,
                CurrentRoute.startTime < end_datetime,
                CurrentRoute.endTime >= start_datetime,
                CurrentRoute.routeStatus == TrackingRouteStatus.CONTINUOUS.value,
            )
            .order_by(CurrentRoute.startTime.asc())
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())


    async def point_count_check_for_route_update(
        self,
        personTracked: int,
        date: date,
    ) -> dict[int, list[TrackingHistory]]:

        routes = await self._get_route_point_counts(
            personTracked=personTracked,
            date=date,
        )

        changed_routes: dict[int, list[TrackingHistory]] = {}

        for route in routes:

            count_stmt = (
                select(func.count(TrackingHistory.trackingId))
                .where(
                    TrackingHistory.personTracked == personTracked,
                    TrackingHistory.dtTracked >= route.startTime,
                    TrackingHistory.dtTracked <= route.endTime,
                )
            )

            actual_count = await self.db.scalar(count_stmt) or 0
            saved_count = route.trackingPointCount or 0

            if actual_count <= saved_count:
                continue

            history_stmt = (
                select(TrackingHistory)
                .where(
                    TrackingHistory.personTracked == personTracked,
                    TrackingHistory.dtTracked >= route.startTime,
                    TrackingHistory.dtTracked <= route.endTime,
                )
                .order_by(
                    TrackingHistory.dtTracked.asc(),
                    TrackingHistory.trackingId.asc(),
                )
            )

            result = await self.db.execute(history_stmt)

            changed_routes[route.routeId] = list(result.scalars().all())

        return changed_routes