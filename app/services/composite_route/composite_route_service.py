import asyncio
import logging
import math
from datetime import date, datetime, time, timedelta
from typing import Optional

from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, MultiLineString, mapping
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import TrackingRouteStatus
from app.models.stops import LitDelayOfflineTracking
from app.models.field_visit import FieldVisit
from app.models.route_plan import LtoPlanStop
from app.models.tracking import TrackingCurrent, TrackingHistory
from app.models.tracking_route import DailyRoute
from app.route_engines.find_route_service import OSRMService
from app.schemas.composite_route_data import (
    BatchCompositeRouteResponse,
    CompositeMapLayers,
    CompositeRouteData,
    CurrentLocation,
    FieldVisitLog,
    LineStringGeometry,
    MultiLineStringGeometry,
    OfflineLayer,
    OfflineLocation,
    OfflinePoint,
    OpenOfflineLayer,
    PhotoLocationLayer,
    PhotoPoint,
    RouteLayer,
    StopLayer,
    StopPoint,
    SubmissionLocationLayer,
    SubmissionPoint,
)

logger = logging.getLogger(__name__)


class CompositeRouteService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.osrm_service = OSRMService()

    # =========================================================
    # 1. SINGLE PERSON COMPOSITE ROUTE
    # =========================================================
    async def get_composite_route(
        self,
        person_tracked: int,
        tracking_date: date,
    ) -> CompositeRouteData:
        day_start = datetime.combine(tracking_date, time.min)
        day_end = day_start + timedelta(days=1)

        # Step 1: Route Layer (DailyRoute + latest 20-min OSRM)
        (
            route_layers,
            total_distance_m,
            route_start_time,
            route_end_time,
        ) = await self._build_route_layer(
            person_tracked=person_tracked,
            tracking_date=tracking_date,
            day_start=day_start,
            day_end=day_end,
        )

        # Step 1.5: Jump Route Layer (DailyRoute where routeStatus == "jump")
        jump_route_layers = await self._build_jump_route_layer(
            person_tracked=person_tracked,
            day_start=day_start,
            day_end=day_end,
        )        

        # Step 2: Current Location Layer (TrackingCurrent + travelMode)
        current_location = await self._build_current_location(
            person_tracked=person_tracked,
            tracking_date=tracking_date,
        )

        # Step 3: Stop Layer
        stop_layer, total_stop_duration_sec = await self._build_stop_layer(
            person_tracked=person_tracked,
            day_start=day_start,
            day_end=day_end,
        )

        # Step 4: Offline & Open Offline Layers
        (
            offline_layer,
            open_offline_layer,
            total_offline_duration_sec,
        ) = await self._build_offline_layers(
            person_tracked=person_tracked,
            day_start=day_start,
            day_end=day_end,
        )

        # Step 5: Field Visits + Submission & Photo Layers
        (
            field_visits,
            submit_layer,
            photo_layer,
        ) = await self._build_field_visit_layers(
            person_tracked=person_tracked,
            day_start=day_start,
            day_end=day_end,
        )

        # Step 6: Elapsed duration & summary
        total_elapsed_duration_sec = 0.0
        if route_start_time and route_end_time and route_end_time > route_start_time:
            total_elapsed_duration_sec = round(
                (route_end_time - route_start_time).total_seconds(), 2
            )

        open_count = len(open_offline_layer.open_offline_events)

        map_layers = CompositeMapLayers(
            route=route_layers,
            jump_route=jump_route_layers,
            current_location=current_location,
            stop=stop_layer,
            offline=offline_layer,
            open_offline=open_offline_layer,
            submit_location=submit_layer,
            photo_location=photo_layer,
        )

        return CompositeRouteData(
            person_tracked=person_tracked,
            tracking_date=tracking_date,
            start_time=route_start_time,
            end_time=route_end_time,
            last_tracked_at=(
                current_location.dt_tracked if current_location else route_end_time
            ),
            # Field visit statistics
            total_submission_count=len(submit_layer.submission_locations),
            total_photo_location_count=len(photo_layer.photo_locations),
            # Stop statistics
            total_stop_location_count=len(stop_layer.stop_points),
            total_stop_duration_sec=total_stop_duration_sec,
            # Offline statistics
            total_offline_location_count=len(offline_layer.offline_locations),
            total_offline_duration_sec=round(total_offline_duration_sec, 2),
            total_open_offline_count=open_count,
            is_currently_offline=open_count > 0,
            # Route statistics
            total_distance_m=round(total_distance_m, 2),
            total_elapsed_duration_sec=total_elapsed_duration_sec,
            # Layers & business records
            map_layers=map_layers,
            field_visits=field_visits,
        )

    # =========================================================
    # 2. BATCH COMPOSITE ROUTE
    # =========================================================
    async def get_batch_composite_routes(
        self,
        person_tracked_ids: list[int],
        tracking_date: date,
    ) -> BatchCompositeRouteResponse:
        items: list[CompositeRouteData] = []
        for person_id in person_tracked_ids:
            try:
                item = await self.get_composite_route(
                    person_tracked=person_id,
                    tracking_date=tracking_date,
                )
                items.append(item)
            except Exception:
                logger.exception(
                    "Failed to build composite route for person_tracked=%s date=%s",
                    person_id,
                    tracking_date,
                )
        return BatchCompositeRouteResponse(
            tracking_date=tracking_date,
            total_count=len(items),
            items=items,
        )

    # =========================================================
    # PRIVATE LAYER BUILDERS
    # =========================================================
    async def _build_route_layer(
        self,
        person_tracked: int,
        tracking_date: date,
        day_start: datetime,
        day_end: datetime,
    ) -> tuple[list[RouteLayer], float, Optional[datetime], Optional[datetime]]:
        stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.personTracked == person_tracked,
                DailyRoute.routeStatus == TrackingRouteStatus.CONTINUOUS.value,
                DailyRoute.startTime >= day_start,
                DailyRoute.startTime < day_end,
            )
            .order_by(DailyRoute.startTime.asc())
        )
        result = await self.db.execute(stmt)
        daily_routes = list(result.scalars().all())

        route_layers: list[RouteLayer] = []
        total_distance_m = 0.0
        start_time: Optional[datetime] = None
        last_saved_end_time: Optional[datetime] = None

        for route in daily_routes:
            if start_time is None or (route.startTime and route.startTime < start_time):
                start_time = route.startTime
            if route.endTime and (
                last_saved_end_time is None or route.endTime > last_saved_end_time
            ):
                last_saved_end_time = route.endTime

            dist = float(route.distance_m or 0.0)
            dur = float(route.actual_moving_time_sec or 0.0)
            avg_speed = (
                float(route.average_speed_kmh)
                if route.average_speed_kmh is not None
                else (round((dist / dur) * 3.6, 2) if dur > 0 else 0.0)
            )
            total_distance_m += dist

            geom_model: Optional[MultiLineStringGeometry] = None
            if route.route_geom is not None:
                try:
                    shape = to_shape(route.route_geom)
                    if not shape.is_empty:
                        if shape.geom_type == "LineString" and len(shape.coords) >= 2:
                            shape = MultiLineString([shape])
                        if shape.geom_type == "MultiLineString":
                            geom_model = MultiLineStringGeometry.model_validate(
                                mapping(shape)
                            )
                except Exception:
                    logger.exception(
                        "Failed to parse DailyRoute geometry. routeId=%s",
                        route.routeId,
                    )

            route_layers.append(
                RouteLayer(
                    route_id=route.routeId,
                    distance_m=round(dist, 2),
                    duration_sec=round(dur, 2),
                    average_speed_kmh=round(avg_speed, 2),
                    tracking_point_count=int(route.trackingPointCount or 0),
                    route_geom=geom_model,
                )
            )

        # Fetch latest TrackingHistory points after last DailyRoute endTime
        conditions = [
            TrackingHistory.personTracked == person_tracked,
            TrackingHistory.dtTracked >= day_start,
            TrackingHistory.dtTracked < day_end,
        ]
        if last_saved_end_time is not None:
            conditions.append(TrackingHistory.dtTracked >= last_saved_end_time)

        th_stmt = (
            select(TrackingHistory)
            .where(*conditions)
            .order_by(TrackingHistory.dtTracked.asc())
        )
        th_res = await self.db.execute(th_stmt)
        new_points = list(th_res.scalars().all())

        valid_times = [p.dtTracked for p in new_points if p.dtTracked is not None]
        end_time = valid_times[-1] if valid_times else last_saved_end_time
        if start_time is None and valid_times:
            start_time = valid_times[0]

        coords: list[tuple[float, float]] = []
        for p in new_points:
            if p.trackingLatitude is None or p.trackingLongitude is None:
                continue
            lat, lon = float(p.trackingLatitude), float(p.trackingLongitude)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            c = (lon, lat)
            if not coords or coords[-1] != c:
                coords.append(c)

        if len(set(coords)) >= 2:
            try:
                routed = await asyncio.to_thread(
                    self.osrm_service.simple_route, coords
                )
                if routed:
                    dist_m = float(routed.get("distance") or 0.0)
                    dur_s = float(routed.get("duration") or 0.0)
                    raw_geom = routed.get("geometry")

                    if (
                        raw_geom
                        and self.osrm_service._is_valid_route_distance(
                            dist_m, coords[0], coords[-1]
                        )
                    ):
                        line_coords = raw_geom.get("coordinates", [])
                        if len(line_coords) >= 2:
                            line = LineString(line_coords)
                            if not line.is_empty and line.is_valid:
                                total_distance_m += dist_m
                                avg_spd = (
                                    round((dist_m / dur_s) * 3.6, 2)
                                    if dur_s > 0
                                    else 0.0
                                )
                                live_geom = MultiLineStringGeometry.model_validate(
                                    mapping(MultiLineString([line]))
                                )
                                route_layers.append(
                                    RouteLayer(
                                        route_id=0,
                                        distance_m=round(dist_m, 2),
                                        duration_sec=round(dur_s, 2),
                                        average_speed_kmh=avg_spd,
                                        tracking_point_count=len(new_points),
                                        route_geom=live_geom,
                                    )
                                )
            except Exception:
                logger.exception(
                    "OSRM live segment failed. person_tracked=%s date=%s",
                    person_tracked,
                    tracking_date,
                )

        return route_layers, total_distance_m, start_time, end_time

    async def _build_current_location(
        self,
        person_tracked: int,
        tracking_date: date,
    ) -> Optional[CurrentLocation]:
        stmt = select(TrackingCurrent).where(
            TrackingCurrent.personTracked == person_tracked
        )
        res = await self.db.execute(stmt)
        current = res.scalar_one_or_none()
        if current is None:
            return None

        plan_stmt = (
            select(LtoPlanStop.travelMode)
            .where(
                LtoPlanStop.planBy == person_tracked,
                LtoPlanStop.planDate == tracking_date,
                LtoPlanStop.travelMode.isnot(None),
            )
            .limit(1)
        )
        plan_res = await self.db.execute(plan_stmt)
        travel_mode = plan_res.scalar_one_or_none()

        return CurrentLocation(
            person_tracked=current.personTracked,
            current_latitude=current.currentLatitude,
            current_longitude=current.currentLongitude,
            tracking_accuracy=current.trackingAccuracy,
            tracking_speed=current.trackingSpeed,
            tracking_heading=current.trackingHeading,
            battery_percentage=current.batteryPercentage,
            travel_mode=travel_mode,
            dt_tracked=current.dtTracked,
            dt_updated=current.dtUpdated,
        )

    async def _build_stop_layer(
        self,
        person_tracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> tuple[StopLayer, int]:
        stmt = (
            select(LitDelayOfflineTracking)
            .where(
                LitDelayOfflineTracking.personTracked == person_tracked,
                LitDelayOfflineTracking.eventType == "STOP",
                LitDelayOfflineTracking.startTime >= day_start,
                LitDelayOfflineTracking.startTime < day_end,
            )
            .order_by(LitDelayOfflineTracking.startTime.asc())
        )
        result = await self.db.execute(stmt)
        rows = list(result.scalars().all())

        stop_points: list[StopPoint] = []
        total_duration = 0

        for row in rows:
            if row.latitude is None or row.longitude is None:
                continue
            dur = int(row.duration_sec or 0)
            total_duration += dur
            stop_points.append(
                StopPoint(
                    stop_id=row.id,
                    latitude=row.latitude,
                    longitude=row.longitude,
                    start_time=row.startTime,
                    end_time=row.endTime,
                    duration_sec=dur,
                    status=row.status,
                    event_type=row.eventType,
                )
            )

        return StopLayer(stop_points=stop_points), total_duration

    async def _build_offline_layers(
        self,
        person_tracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> tuple[OfflineLayer, OpenOfflineLayer, float]:
        stmt = (
            select(LitDelayOfflineTracking)
            .where(
                LitDelayOfflineTracking.personTracked == person_tracked,
                LitDelayOfflineTracking.eventType.in_(["OFFLINE", "GPS_DELAY"]),
                LitDelayOfflineTracking.startTime >= day_start,
                LitDelayOfflineTracking.startTime < day_end,
            )
            .order_by(LitDelayOfflineTracking.startTime.asc())
        )
        result = await self.db.execute(stmt)
        rows = list(result.scalars().all())

        offline_locations: list[OfflineLocation] = []
        open_offline_events: list[OfflinePoint] = []
        total_duration = 0.0

        for row in rows:
            dur = int(row.duration_sec or 0)
            total_duration += dur

            offline_point = OfflinePoint(
                offline_id=row.id,
                latitude=row.latitude,
                longitude=row.longitude,
                start_time=row.startTime,
                end_time=row.endTime,
                duration_sec=dur,
                status=row.status,
                event_type=row.eventType,
                alert_type=row.alertType,
            )

            # Separate currently OPEN offline/delay events
            if (row.status or "").upper() == "OPEN":
                open_offline_events.append(offline_point)

            origin_coord, dest_coord = await self._resolve_offline_endpoints(row)
            if origin_coord is None or dest_coord is None:
                continue

            origin_lon, origin_lat = origin_coord
            dest_lon, dest_lat = dest_coord

            curve_coords = self._generate_curve_line(
                origin=(origin_lon, origin_lat),
                destination=(dest_lon, dest_lat),
                arc_ratio=0.15,
                curve_points=30,
            )
            curve_geom = (
                LineStringGeometry(coordinates=[[c[0], c[1]] for c in curve_coords])
                if len(curve_coords) >= 2
                else None
            )

            offline_locations.append(
                OfflineLocation(
                    offline_data=offline_point,
                    origin_latitude=origin_lat,
                    origin_longitude=origin_lon,
                    destination_latitude=dest_lat,
                    destination_longitude=dest_lon,
                    curve_geom=curve_geom,
                )
            )

        return (
            OfflineLayer(offline_locations=offline_locations),
            OpenOfflineLayer(open_offline_events=open_offline_events),
            total_duration,
        )

    async def _build_field_visit_layers(
        self,
        person_tracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> tuple[list[FieldVisitLog], SubmissionLocationLayer, PhotoLocationLayer]:
        stmt = (
            select(FieldVisit)
            .where(
                FieldVisit.submitBy == person_tracked,
                FieldVisit.submitTimestamp >= day_start,
                FieldVisit.submitTimestamp < day_end,
            )
            .order_by(FieldVisit.submitTimestamp.asc())
        )
        result = await self.db.execute(stmt)
        rows = list(result.scalars().all())

        field_visits: list[FieldVisitLog] = []
        submission_points: list[SubmissionPoint] = []
        photo_points: list[PhotoPoint] = []

        for row in rows:
            submit_pt: Optional[SubmissionPoint] = None
            if row.submitLatitude is not None and row.submitLongitude is not None:
                submit_pt = SubmissionPoint(
                    latitude=row.submitLatitude,
                    longitude=row.submitLongitude,
                    submit_timestamp=row.submitTimestamp,
                )
                submission_points.append(submit_pt)

            photo_pt: Optional[PhotoPoint] = None
            if row.photoLatitude is not None and row.photoLongitude is not None:
                photo_pt = PhotoPoint(
                    latitude=row.photoLatitude,
                    longitude=row.photoLongitude,
                    photo_timestamp=row.photoTimestamp or row.submitTimestamp,
                    photo_url=row.url,
                )
                photo_points.append(photo_pt)

            field_visits.append(
                FieldVisitLog(
                    id=row.id,
                    journal_id=row.journalId,
                    plan_stop_id=row.planStopId,
                    case_id=row.caseId,
                    collection_type=row.collectionType,
                    photo_status=row.photoStatus,
                    submit_location=submit_pt,
                    photo_location=photo_pt,
                )
            )

        return (
            field_visits,
            SubmissionLocationLayer(submission_locations=submission_points),
            PhotoLocationLayer(photo_locations=photo_points),
        )

    # =========================================================
    # GEOMETRY & TRACKING HELPERS
    # =========================================================
    async def _resolve_offline_endpoints(
        self,
        event: LitDelayOfflineTracking,
    ) -> tuple[Optional[tuple[float, float]], Optional[tuple[float, float]]]:
        ids = [
            tid
            for tid in (event.startTrackingId, event.endTrackingId)
            if tid is not None
        ]
        if not ids:
            if event.latitude is not None and event.longitude is not None:
                coord = (float(event.longitude), float(event.latitude))
                return coord, coord
            return None, None

        stmt = select(TrackingHistory).where(TrackingHistory.trackingId.in_(ids))
        res = await self.db.execute(stmt)
        by_id = {p.trackingId: p for p in res.scalars().all()}

        start_pt = by_id.get(event.startTrackingId)
        end_pt = by_id.get(event.endTrackingId)

        origin = (
            (float(start_pt.trackingLongitude), float(start_pt.trackingLatitude))
            if start_pt
            else (
                (float(event.longitude), float(event.latitude))
                if event.latitude is not None and event.longitude is not None
                else None
            )
        )
        dest = (
            (float(end_pt.trackingLongitude), float(end_pt.trackingLatitude))
            if end_pt
            else origin
        )
        return origin, dest

    @staticmethod
    def _generate_curve_line(
        origin: tuple[float, float],
        destination: tuple[float, float],
        arc_ratio: float = 0.15,
        curve_points: int = 30,
    ) -> list[tuple[float, float]]:
        """Quadratic Bezier curve between origin (lon, lat) and destination (lon, lat)."""
        x1, y1 = origin
        x2, y2 = destination
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy)
        if dist == 0:
            return [origin, destination]

        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        nx, ny = -dy / dist, dx / dist
        cx = mx + nx * dist * arc_ratio
        cy = my + ny * dist * arc_ratio

        return [
            (
                (1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t ** 2 * x2,
                (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t ** 2 * y2,
            )
            for i in range(curve_points + 1)
            for t in (i / curve_points,)
        ]

    async def _build_jump_route_layer(
        self,
        person_tracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> list[RouteLayer]:
        stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.personTracked == person_tracked,
                DailyRoute.routeStatus == TrackingRouteStatus.JUMP.value,
                DailyRoute.startTime >= day_start,
                DailyRoute.startTime < day_end,
            )
            .order_by(DailyRoute.startTime.asc())
        )
        result = await self.db.execute(stmt)
        jump_routes = list(result.scalars().all())

        jump_layers: list[RouteLayer] = []

        for route in jump_routes:
            dist = float(route.distance_m or 0.0)
            dur = float(route.actual_moving_time_sec or 0.0)
            avg_speed = (
                float(route.average_speed_kmh)
                if route.average_speed_kmh is not None
                else (round((dist / dur) * 3.6, 2) if dur > 0 else 0.0)
            )

            geom_model: Optional[MultiLineStringGeometry] = None
            if route.route_geom is not None:
                try:
                    shape = to_shape(route.route_geom)
                    if not shape.is_empty:
                        if shape.geom_type == "LineString" and len(shape.coords) >= 2:
                            shape = MultiLineString([shape])
                        if shape.geom_type == "MultiLineString":
                            geom_model = MultiLineStringGeometry.model_validate(
                                mapping(shape)
                            )
                except Exception:
                    logger.exception(
                        "Failed to parse JUMP DailyRoute geometry. routeId=%s",
                        route.routeId,
                    )

            jump_layers.append(
                RouteLayer(
                    route_id=route.routeId,
                    route_status=TrackingRouteStatus.JUMP.value,
                    start_tracking_id=route.startTrackingId,
                    end_tracking_id=route.endTrackingId,
                    start_time=route.startTime,
                    end_time=route.endTime,
                    distance_m=round(dist, 2),
                    duration_sec=round(dur, 2),
                    average_speed_kmh=round(avg_speed, 2),
                    tracking_point_count=int(route.trackingPointCount or 0),
                    route_geom=geom_model,
                )
            )

        return jump_layers