import asyncio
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

        # ကြားထဲမှာ JUMP ခံနေတဲ့ route တွေကို မျဉ်းဖြောင့်နဲ့ ပြန်မဆက်မိအောင် None ထားပါ
        previous_route_end_coord = None

        (
            geom_dict,
            coordinates,
            osrm_distance_m,
            osrm_duration_sec,
            method,
        ) = await self.helper.generate_continuous_geometry(
            points=points,
            previous_route_end_coord=previous_route_end_coord,
        )

        has_real_route = (
            "osrm_match_hybrid" in method
            or "nearest_snap_then_route_hybrid" in method
        )
        is_fallback = (
            not has_real_route
            or geom_dict is None
            or method in {"RAW_GPS_FALLBACK", "FIXED_START_SINGLE_POINT", "match_failed"}
        )

        # match_route fail ဖြစ်ရင် JUMP ထဲ မထည့်ဘဲ simple_route နဲ့ လမ်းအတိုင်း စမ်းဆွဲမယ်
        if is_fallback:
            logger.info(
                "Continuous match fallback -> trying simple_route: person=%s, points=%s, method=%s",
                personTracked,
                len(points),
                method,
            )

            try:
                coords_list = [
                    (float(p.trackingLongitude), float(p.trackingLatitude))
                    for p in points
                    if p.trackingLongitude is not None and p.trackingLatitude is not None
                ]
                if len(coords_list) >= 2:
                    routed = await asyncio.to_thread(
                        self.helper.osrm_service.simple_route,
                        coordinates=coords_list,
                    )
                    (
                        sr_geom_dict,
                        sr_flat_coords,
                        sr_dist_m,
                        sr_dur_sec,
                    ) = self.helper._extract_osrm_payload(routed)

                    if (
                        sr_geom_dict
                        and len(sr_flat_coords) >= 2
                        and sr_dist_m is not None
                        and self.helper.osrm_service._is_valid_route_distance(
                            sr_dist_m, coords_list[0], coords_list[-1]
                        )
                    ):
                        geom_dict = sr_geom_dict
                        coordinates = sr_flat_coords
                        osrm_distance_m = sr_dist_m
                        osrm_duration_sec = sr_dur_sec
                        method = "simple_route_fallback_continuous"
                        is_fallback = False
            except Exception as exc:
                logger.warning(
                    "simple_route fallback also failed for person=%s (%s->%s): %s",
                    personTracked,
                    points[0].trackingId,
                    points[-1].trackingId,
                    exc,
                )

        # simple_route ပါ fail ဖြစ်ရင် skip လုပ်မယ် (JUMP ထဲ မထည့်တော့ပါ)
        if is_fallback:
            if existing_route:
                await self.db.delete(existing_route)
                await self.db.flush()
            return None

        if len(coordinates) < 2 or method in {
            "SKIPPED_ALL_JUMP_OR_INSUFFICIENT",
            "NO_VALID_POINTS",
            "STATIONARY_OR_INSUFFICIENT",
        }:
            logger.info(
                "Skipping CurrentRoute save: person=%s, points=%s, method=%s",
                personTracked,
                len(points),
                method,
            )
            return None

        # MultiLineString သို့မဟုတ် LineString ကို မပျက်စီးဘဲ တိုက်ရိုက် သိမ်းမယ်
        if geom_dict.get("type") == "MultiLineString":
            route_geom = self.line_service.create_multilinestring([geom_dict])
        else:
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

   
    
    async def save_or_update_jump_route(
        self,
        routePlanId: int | None,
        personTracked: int,
        segment: dict[str, Any],
        existing_route: CurrentRoute | None,
    ) -> tuple[CurrentRoute, list[tuple[float, float]], str] | None:

        previous_point = segment["previous_point"]
        last_jump_point = segment["last_jump_point"]
        points = segment["points"]

        (
            coordinates,
            distance_m,
            method,
        ) = await self.helper.generate_jump_geometry(
            previous_point=previous_point,
            last_jump_point=last_jump_point,
            arc_ratio=0.15,
            curve_points=30,
        )

        if len(coordinates) < 2:
            return None

        route_geom = self.line_service.create_linestring(coordinates)

        if route_geom is None:
            return None

        duration_sec = max(
            (last_jump_point.dtTracked - previous_point.dtTracked).total_seconds(),
            0.0,
        )

        average_speed_kmh = (
            (distance_m / duration_sec) * 3.6
            if distance_m is not None and duration_sec > 0
            else None
        )

        now = datetime.now(TIMEZONE).replace(tzinfo=None)

        payload = {
            "routePlanId": routePlanId,
            "personTracked": personTracked,
            "routeStatus": TrackingRouteStatus.JUMP.value,
            "startTime": previous_point.dtTracked,
            "endTime": last_jump_point.dtTracked,
            "startTrackingId": previous_point.trackingId,
            "endTrackingId": last_jump_point.trackingId,
            "distance_m": distance_m,
            "actual_moving_time_sec": duration_sec,
            "expected_moving_time_sec": None,
            "average_speed_kmh": average_speed_kmh,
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
            "Jump CurrentRoute %s: person=%s, routeId=%s, from=%s, to=%s, points=%s, method=%s",
            action,
            personTracked,
            route.routeId,
            previous_point.trackingId,
            last_jump_point.trackingId,
            len(points),
            method,
        )

        return route, coordinates, action


    async def update_daily_route(
        self,
        personTracked: int,
        planDate: date,
        route_status: str = TrackingRouteStatus.CONTINUOUS.value,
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
                CurrentRoute.routeStatus == route_status,
            )
            .order_by(CurrentRoute.startTime.asc())
        )

        result = await self.db.execute(stmt)
        rows = result.all()

        if not rows:
            return None

        now = datetime.now(TIMEZONE).replace(tzinfo=None)

        # ---------------------------------------------------------
        # JUMP route များအတွက် Merge မလုပ်ဘဲ segment တစ်ခုချင်းစီ သီးသန့်သိမ်းမည်
        # ---------------------------------------------------------
        if route_status == TrackingRouteStatus.JUMP.value:
            # Duplicate / အဟောင်းတွေ မကျန်အောင် ဒီနေ့အတွက် ရှိပြီးသား JUMP DailyRoute ကို အရင်ဖျက်မယ်
            existing_jump_stmt = select(DailyRoute).where(
                DailyRoute.personTracked == personTracked,
                DailyRoute.startTime >= start_datetime,
                DailyRoute.startTime < end_datetime,
                DailyRoute.routeStatus == TrackingRouteStatus.JUMP.value,
            )
            existing_jump_result = await self.db.execute(existing_jump_stmt)
            for old_row in existing_jump_result.scalars().all():
                await self.db.delete(old_row)
            await self.db.flush()

            created_jump_rows: list[DailyRoute] = []

            for row in rows:
                route = row[0]
                if not row.route_geojson:
                    continue

                geom_dict = json.loads(row.route_geojson)
                coords = geom_dict.get("coordinates", [])

                if geom_dict.get("type") == "MultiLineString":
                    segment_geom = self.line_service.create_multilinestring([geom_dict])
                else:
                    segment_geom = self.line_service.create_linestring(coords)

                if segment_geom is None:
                    continue

                daily_jump = DailyRoute(
                    routePlanId=route.routePlanId,
                    personTracked=personTracked,
                    routeStatus=TrackingRouteStatus.JUMP.value,
                    startTime=route.startTime,
                    endTime=route.endTime,
                    startTrackingId=route.startTrackingId,
                    endTrackingId=route.endTrackingId,
                    distance_m=round(route.distance_m or 0.0, 2),
                    actual_moving_time_sec=round(route.actual_moving_time_sec or 0.0, 2),
                    expected_moving_time_sec=None,
                    average_speed_kmh=route.average_speed_kmh,
                    trackingPointCount=route.trackingPointCount or 0,
                    route_geom=segment_geom,
                    dtCreated=now,
                    updatedAt=now,
                )
                self.db.add(daily_jump)
                created_jump_rows.append(daily_jump)

            await self.db.flush()

            logger.info(
                "DailyRoute (jump) saved as separate segments: person=%s, date=%s, count=%s",
                personTracked,
                planDate,
                len(created_jump_rows),
            )
            return created_jump_rows[-1] if created_jump_rows else None

        # ---------------------------------------------------------
        # CONTINUOUS route များအတွက် မူလအတိုင်း MultiLineString merge လုပ်မည်
        # ---------------------------------------------------------
        routes = [row[0] for row in rows]

        geometries = [
            json.loads(row.route_geojson)
            for row in rows
            if row.route_geojson
        ]

        merged_geom = self.line_service.create_multilinestring(geometries)

        if merged_geom is None:
            return None

        total_distance = sum(r.distance_m or 0.0 for r in routes)
        actual_time = sum(r.actual_moving_time_sec or 0.0 for r in routes)
        expected_time = sum(r.expected_moving_time_sec or 0.0 for r in routes)

        average_speed = (
            round(total_distance / actual_time * 3.6, 2)
            if actual_time > 0
            else None
        )

        tracking_count = sum(
            r.trackingPointCount or 0 for r in routes
        ) - max(len(routes) - 1, 0)

        payload = {
            "routePlanId": routes[0].routePlanId,
            "personTracked": personTracked,
            "routeStatus": route_status,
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

        daily_stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.personTracked == personTracked,
                DailyRoute.startTime >= start_datetime,
                DailyRoute.startTime < end_datetime,
                DailyRoute.routeStatus == route_status,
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
            "DailyRoute (%s) %s: person=%s, date=%s, segments=%s, distance=%.2fm",
            route_status,
            action,
            personTracked,
            planDate,
            len(routes),
            total_distance,
        )

        return daily_route