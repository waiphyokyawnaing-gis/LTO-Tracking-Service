from datetime import timedelta, time, datetime, date
import json
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.tracking_route import DailyRoute, CurrentRoute
from app.core.constants import TrackingRouteStatus
from app.models.tracking import TrackingHistory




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

    @staticmethod
    def _day_bounds(target_date: date) -> tuple[datetime, datetime]:
        start_dt = datetime.combine(target_date, time.min)
        end_dt = start_dt + timedelta(days=1)
        return start_dt, end_dt

    async def get_current_routes_by_date(
        self,
        personTracked: int,
        planDate: date,
        route_status: str | None = None,
    ) -> list[CurrentRoute]:
        start_dt, end_dt = self._day_bounds(planDate)

        stmt = (
            select(CurrentRoute)
            .where(
                CurrentRoute.personTracked == personTracked,
                CurrentRoute.startTime >= start_dt,
                CurrentRoute.startTime < end_dt,
            )
            .order_by(CurrentRoute.startTime.asc(), CurrentRoute.routeId.asc())
        )

        if route_status is not None:
            stmt = stmt.where(
                func.lower(CurrentRoute.routeStatus) == route_status.strip().lower()
            )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_continuous_segments_with_geojson(
        self,
        personTracked: int,
        planDate: date,
    ) -> list[tuple[CurrentRoute, str | None]]:
        start_dt, end_dt = self._day_bounds(planDate)
        continuous_status = TrackingRouteStatus.CONTINUOUS.value.lower()

        stmt = (
            select(
                CurrentRoute,
                func.ST_AsGeoJSON(CurrentRoute.route_geom).label("route_geojson"),
            )
            .where(
                CurrentRoute.personTracked == personTracked,
                CurrentRoute.startTime >= start_dt,
                CurrentRoute.startTime < end_dt,
                func.lower(CurrentRoute.routeStatus) == continuous_status,
            )
            .order_by(CurrentRoute.startTime.asc(), CurrentRoute.routeId.asc())
        )

        result = await self.db.execute(stmt)
        return list(result.all())

    async def get_daily_route_record(
        self,
        personTracked: int,
        planDate: date,
    ) -> DailyRoute | None:
        start_dt, end_dt = self._day_bounds(planDate)
        continuous_status = TrackingRouteStatus.CONTINUOUS.value.lower()

        stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.personTracked == personTracked,
                DailyRoute.startTime >= start_dt,
                DailyRoute.startTime < end_dt,
                func.lower(DailyRoute.routeStatus) == continuous_status,
            )
            .order_by(DailyRoute.routeId.asc())
            .limit(1)
        )

        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_active_person_ids_for_date(
        self,
        planDate: date,
    ) -> list[int]:
        """
        Return distinct personTracked IDs that either have tracking points on
        planDate or have pending route updates.
        """
        start_dt, end_dt = self._day_bounds(planDate)

        stmt = (
            select(TrackingHistory.personTracked)
            .where(
                TrackingHistory.dtTracked >= start_dt,
                TrackingHistory.dtTracked < end_dt,
            )
            .distinct()
            .order_by(TrackingHistory.personTracked.asc())
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    # ==========================================
    # REPOSITORIES FOR REPLAY ROUTE
    # ==========================================
    # 1. Get daily from Daily Route Model
    # ==========================================
    async def get_daily_routes_from_daily_route(
            self,
            person_tracked: int,
            replay_date: date
        ):

            start_datetime = datetime.combine(
                replay_date,
                time.min
            )

            end_datetime = (
                start_datetime + timedelta(days=1)
            )

            stmt = (
                select(DailyRoute)
                .where(
                    DailyRoute.personTracked == person_tracked,

                    DailyRoute.startTime < end_datetime,

                    or_(
                        DailyRoute.endTime >= start_datetime,
                        DailyRoute.endTime.is_(None)
                    )
                )
                .order_by(
                    DailyRoute.startTime.asc(),
                    DailyRoute.routeId.asc()
                )
            )

            result = await self.db.execute(stmt)

            return result.scalars().all()

    # ==============================================
    # 2. Finding match route
    # ==============================================
    @staticmethod
    def find_matching_route(
        routes,
        start_record,
        end_record
    ):

        candidates = []

        for route in routes:

            if route.endTrackingId is None:
                continue

            contains_start = (
                route.startTrackingId
                <= start_record.trackingId
                <= route.endTrackingId
            )

            contains_end = (
                route.startTrackingId
                <= end_record.trackingId
                <= route.endTrackingId
            )

            if contains_start and contains_end:
                candidates.append(route)

        if not candidates:
            return None

        # Prefer the most specific matching route.
        return min(
            candidates,
            key=lambda route: (
                route.endTrackingId - route.startTrackingId,
                route.routeId
            )
        )

    async def get_daily_routes_for_live_route(
        self,
        person_tracked: int,
        replay_date: date,
    ) -> list[DailyRoute]:
        start_datetime = datetime.combine(replay_date, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(
                DailyRoute,
                func.ST_AsGeoJSON(
                    func.ST_Multi(DailyRoute.route_geom)
                ).label("route_geom_geojson"),
            )
            .where(
                DailyRoute.personTracked == person_tracked,
                DailyRoute.routeStatus == "continuous",
                DailyRoute.startTime < end_datetime,
                or_(
                    DailyRoute.endTime >= start_datetime,
                    DailyRoute.endTime.is_(None),
                ),
            )
            .order_by(
                DailyRoute.startTime.asc(),
                DailyRoute.routeId.asc(),
            )
        )

        result = await self.db.execute(stmt)
        rows = result.all()

        routes: list[DailyRoute] = []
        for route_record, geometry_json in rows:
            route_record.route_geom = (
                json.loads(geometry_json) if geometry_json else None
            )
            routes.append(route_record)

        return routes