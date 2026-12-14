from datetime import time, date, datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from zoneinfo import ZoneInfo
from typing import Any
import logging
import json

from app.services.tracking_route.route_helper import RouteHelper
from app.models.tracking_route import CurrentRoute, DailyRoute
from app.core.constants import TrackingRouteStatus
from app.config import settings
from app.services.tracking_route.constant import JUMP_STATUSES
from app.services.tracking_route.linestring import LineStringService

TIMEZONE = ZoneInfo(settings.TIMEZONE)

logger = logging.getLogger(__name__)

class UpdateSave:
    def __init__(self, db: AsyncSession):
            self.db = db
            self.helper = RouteHelper(db)
            self.line_service = LineStringService()

    # 5. Save or update CurrentRoute
    async def save_or_update_current_route(
        self,
        routePlanId: int | None,
        personTracked: int,
        segment: dict[str, Any],
        existing_route: CurrentRoute | None,
    ) -> tuple[CurrentRoute, list[tuple[float, float]], str] | None:

        points = segment["points"]

        if len(points) < 2:
            return None

        (
            coordinates,
            osrm_distance_m,
            osrm_duration_sec,
            method,
        ) = await self.helper.generate_continuous_geometry(points)

        if len(coordinates) < 2:
            return None

        route_geom = self.line_service.create_linestring(coordinates)

        if route_geom is None:
            return None

        # Only normal movement points contribute to movement duration.
        normal_points = [
            p for p in points
            if (p.movement_status or "").upper() not in JUMP_STATUSES
        ]

        metrics = self.helper.calculate_segment_metrics(
            normal_points,
            osrm_distance_m,
            osrm_duration_sec,
        )

        now = datetime.now(TIMEZONE).replace(tzinfo=None)

        payload = {
            "routePlanId": routePlanId,
            "personTracked": personTracked,
            "routeStatus": TrackingRouteStatus.CONTINUOUS.value,
            "startTime": points[0].dtTracked,
            "endTime": points[-1].dtTracked,
            "startTrackingId": points[0].trackingId,
            "endTrackingId": points[-1].trackingId,
            "distance_m": metrics["distance_m"],
            "actual_moving_time_sec": metrics["actual_moving_time_sec"],
            "expected_moving_time_sec": metrics["expected_moving_time_sec"],
            "average_speed_kmh": metrics["average_speed_kmh"],
            "trackingPointCount": len(points),
            "route_geom": route_geom,
            "updatedAt": now,
        }

        if existing_route:

            for key, value in payload.items():
                setattr(existing_route, key, value)

            route = existing_route
            action = "updated"

        else:

            payload["dtCreated"] = now

            route = CurrentRoute(**payload)

            self.db.add(route)
            action = "created"

        await self.db.flush()

        logger.info(
            "CurrentRoute %s: person=%s, routeId=%s, points=%s, method=%s",
            action,
            personTracked,
            route.routeId,
            len(points),
            method,
        )

        return route, coordinates, action


    async def update_daily_route(
        self,
        personTracked: int,
        planDate: date,
    ) -> DailyRoute | None:

        start_datetime = datetime.combine(planDate, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(
                CurrentRoute,
                func.ST_AsGeoJSON(
                    CurrentRoute.route_geom
                ).label("route_geojson"),
            )
            .where(
                CurrentRoute.personTracked == personTracked,
                CurrentRoute.startTime >= start_datetime,
                CurrentRoute.startTime < end_datetime,
                CurrentRoute.routeStatus
                == TrackingRouteStatus.CONTINUOUS.value,
            )
            .order_by(CurrentRoute.startTime.asc())
        )

        result = await self.db.execute(stmt)

        rows = result.all()

        if not rows:
            return None

        routes = [row[0] for row in rows]

        geometries = [
            json.loads(row.route_geojson)
            for row in rows
            if row.route_geojson
        ]

        merged_geom = self.line_service.create_multilinestring(geometries)

        if merged_geom is None:
            return None

        # Aggregate metrics
        total_distance = sum(
            r.distance_m or 0.0 for r in routes
        )

        actual_time = sum(
            r.actual_moving_time_sec or 0.0 for r in routes
        )

        expected_time = sum(
            r.expected_moving_time_sec or 0.0 for r in routes
        )

        average_speed = (
            round(total_distance / actual_time * 3.6, 2)
            if actual_time > 0
            else None
        )

        # Each consecutive segment shares one boundary point.
        tracking_count = sum(
            r.trackingPointCount or 0 for r in routes
        ) - max(len(routes) - 1, 0)

        now = datetime.now(TIMEZONE).replace(tzinfo=None)

        payload = {
            "routePlanId": routes[0].routePlanId,
            "personTracked": personTracked,
            "routeStatus": TrackingRouteStatus.CONTINUOUS.value,

            "startTime": routes[0].startTime,
            "endTime": routes[-1].endTime,

            "startTrackingId": routes[0].startTrackingId,
            "endTrackingId": routes[-1].endTrackingId,

            "distance_m": round(total_distance, 2),
            "actual_moving_time_sec": round(actual_time, 2),
            "expected_moving_time_sec": round(expected_time, 2),

            "average_speed_kmh": average_speed,
            "trackingPointCount": max(tracking_count, 0),

            "route_geom": merged_geom,
            "updatedAt": now,
        }

        # Find existing daily route
        daily_stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.personTracked == personTracked,
                DailyRoute.startTime >= start_datetime,
                DailyRoute.startTime < end_datetime,
            )
        )

        daily_result = await self.db.execute(daily_stmt)

        daily_route = daily_result.scalars().first()

        if daily_route:

            for key, value in payload.items():
                setattr(daily_route, key, value)

            action = "updated"

        else:

            payload["dtCreated"] = now

            daily_route = DailyRoute(**payload)

            self.db.add(daily_route)

            action = "created"

        await self.db.flush()

        logger.info(
            "DailyRoute %s: person=%s, date=%s, segments=%s, distance=%.2fm",
            action,
            personTracked,
            planDate,
            len(routes),
            total_distance,
        )

        return daily_route