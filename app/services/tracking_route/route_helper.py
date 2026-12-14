from sqlalchemy.ext.asyncio import AsyncSession
from typing import Any
from geoalchemy2.elements import WKTElement
from inspect import isawaitable
from datetime import datetime, timedelta, date, time
from sqlalchemy import select
from zoneinfo import ZoneInfo
from pyproj import Geod
import logging
import asyncio
import json


from app.models.tracking import TrackingHistory
from app.models.tracking_route import CurrentRoute
from app.core.constants import TrackingRouteStatus
from app.utils.curve_line_geometry import create_curved_linestring
from app.config import settings
from app.services.tracking_route.constant import JUMP_STATUSES
from app.repositories.suspicious_clients.suspicious_repository import SuspiciousRepository
from app.route_engines.find_route_service import OSRMService
from app.services.suspicious_clients_service.suspicious_client import SuspiciousClientDetectionService
from app.schemas.suspicious_client import SuspiciousClientDetectRequest


logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo(settings.TIMEZONE)

GEOD = Geod(ellps="WGS84")

class RouteHelper:
    def __init__(self, db: AsyncSession):
        self.db = db   
        self.suspi_repo = SuspiciousRepository(db)
        self.osrm_service = OSRMService()
        self.suspi_service = SuspiciousClientDetectionService(db)

    # 1.Curved geometry generator
    async def create_jump_connector(
        self,
        previous_point: TrackingHistory,
        next_point: TrackingHistory,
        arc_ratio: float = 0.15,
        curve_points: int = 30,
    ) -> list[tuple[float, float]]:

        geometry = create_curved_linestring(
            origin_lat=previous_point.trackingLatitude,
            origin_lon=previous_point.trackingLongitude,
            dest_lat=next_point.trackingLatitude,
            dest_lon=next_point.trackingLongitude,
            arc_ratio=arc_ratio,
            curve_points=curve_points,
            arc_direction=1,
        )

        return [
            (lon, lat)
            for lon, lat in geometry["coordinates"]
        ]

    # 2. Split daily tracking into continuous route segments
    async def split_continuous_segments(
        self,
        points: list[TrackingHistory],
    ) -> list[dict[str, Any]]:

        if len(points) < 2:
            return []

        segments = []

        current_points = [points[0]]
        current_distance = 0.0

        max_distance = settings.MAX_ROUTE_DISTANCE_KM * 1000

        for point in points[1:]:

            is_jump = (
                (point.movement_status or "").upper()
                in JUMP_STATUSES
            )

            edge_distance = (
                0.0 if is_jump else (point.distance_m or 0.0)
            )

            if (
                current_distance + edge_distance > max_distance
                and len(current_points) >= 2
            ):
                segments.append({
                    "points": current_points,
                })

                # Reuse the last point to maintain continuity.
                current_points = [current_points[-1], point]
                current_distance = edge_distance

            else:
                current_points.append(point)
                current_distance += edge_distance

        if len(current_points) >= 2:
            segments.append({
                "points": current_points,
            })

        return segments

    # 3. Generate geometry with jump connectors
    async def generate_continuous_geometry(
        self,
        points: list[TrackingHistory],
    ) -> tuple[
        list[tuple[float, float]],
        float | None,
        float | None,
        str,
    ]:

        runs = []
        current_run = []

        for point in points:

            status = (point.movement_status or "").upper()

            if status in JUMP_STATUSES:

                if current_run:
                    runs.append(current_run)
                    current_run = []

                continue

            if (
                point.trackingLatitude is None
                or point.trackingLongitude is None
            ):
                continue

            current_run.append(point)

        if current_run:
            runs.append(current_run)

        if not runs:
            return [], None, None, "NO_VALID_POINTS"

        merged_coordinates = []

        total_distance_m = 0.0
        total_duration_sec = 0.0

        has_distance = False
        has_duration = False

        methods = []

        previous_run_last_point = None

        for run in runs:

            run_coords = self.get_coordinates(run)

            if not run_coords:
                continue

            # Connect the previous normal run to the next normal run.
            # The jump GPS coordinates are never used.
            if previous_run_last_point is not None:

                connector = self.create_jump_connector(
                    previous_point=previous_run_last_point,
                    next_point=run[0],
                    arc_ratio=0.15,
                    curve_points=30,
                )

                if merged_coordinates and connector:
                    merged_coordinates.extend(connector[1:])

                _, _, connector_distance = GEOD.inv(
                    previous_run_last_point.trackingLongitude,
                    previous_run_last_point.trackingLatitude,
                    run[0].trackingLongitude,
                    run[0].trackingLatitude,
                )

                total_distance_m += connector_distance
                has_distance = True

            # Generate OSRM geometry for normal tracking points.
            if len(run) >= 2:

                (
                    run_geometry,
                    run_distance,
                    run_duration,
                    method,
                ) = await self.generate_segment_geometry(
                    points=run,
                    category=TrackingRouteStatus.CONTINUOUS.value,
                )

                if run_distance is not None:
                    total_distance_m += run_distance
                    has_distance = True

                if run_duration is not None:
                    total_duration_sec += run_duration
                    has_duration = True

                methods.append(method)

            else:
                run_geometry = run_coords
                methods.append("RAW_GPS_SINGLE_POINT")

                # A single-point run has no OSRM route.
                # Its distance is zero within this run.

            if merged_coordinates:
                if merged_coordinates[-1] == run_geometry[0]:
                    merged_coordinates.extend(run_geometry[1:])
                else:
                    merged_coordinates.extend(run_geometry)
            else:
                merged_coordinates.extend(run_geometry)

            previous_run_last_point = run[-1]

        return (
            merged_coordinates,
            total_distance_m if has_distance else None,
            total_duration_sec if has_duration else None,
            "+".join(sorted(set(methods))),
        )

    # 4. Detect which CurrentRoute segments need updating
    async def get_existing_current_routes(
        self,
        personTracked: int,
        planDate: date,
    ) -> list[CurrentRoute]:

        start_datetime = datetime.combine(planDate, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(CurrentRoute)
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

        return list(result.scalars().all())


    def is_route_changed(
        self,
        segment: dict[str, Any],
        existing_route: CurrentRoute | None,
    ) -> bool:

        if existing_route is None:
            return True

        points = segment["points"]

        return (
            len(points) != (existing_route.trackingPointCount or 0)
            or points[-1].trackingId != existing_route.endTrackingId
            or points[0].trackingId != existing_route.startTrackingId
        )

    # 5. Calculate Segment Metrics
    def calculate_segment_metrics(
            self,
            points: list[TrackingHistory],
            osrm_distance_m: float | None,
            osrm_duration_sec: float | None
        ) -> dict[str, float | None]:
            if osrm_distance_m is not None:
                distance_m = osrm_distance_m
            else:
                distance_m = sum(
                    point.distance_m or 0.0
                    for point in points[1:]
                )
    
            actual_moving_time_sec = sum(
                max(point.duration_sec or 0, 0)
                for point in points[1:]
            )
    
            average_speed_kmh = None
            if actual_moving_time_sec > 0:
                average_speed_kmh = (distance_m / actual_moving_time_sec) * 3.6
    
            return {
                "distance_m": distance_m,
                "actual_moving_time_sec": actual_moving_time_sec,
                "expected_moving_time_sec": osrm_duration_sec,
                "average_speed_kmh": average_speed_kmh
            }

    # 6. GET & CLEAN RAW GPS COORDINATES
    
    @staticmethod
    def get_coordinates(
        points: list[TrackingHistory],
        deduplicate_consecutive: bool = True
    ) -> list[tuple[float, float]]:
        coords: list[tuple[float, float]] = []

        for point in points:
            if (
                point.trackingLongitude is None
                or point.trackingLatitude is None
            ):
                continue

            coord = (
                float(point.trackingLongitude),
                float(point.trackingLatitude),
            )

            if deduplicate_consecutive and coords and coords[-1] == coord:
                continue

            coords.append(coord)

        return coords

    # 7. PARSE & CHUNK OSRM GEOMETRY
    @staticmethod
    def _decode_polyline(
        encoded: str,
        precision: int = 5
    ) -> list[tuple[float, float]]:
        """
        Decode an OSRM encoded polyline string into (lon, lat) tuples.
        """
        coordinates: list[tuple[float, float]] = []
        index = 0
        lat = 0
        lon = 0
        factor = 10 ** precision

        while index < len(encoded):
            for is_lon in (False, True):
                shift = 0
                result = 0
                while True:
                    byte = ord(encoded[index]) - 63
                    index += 1
                    result |= (byte & 0x1F) << shift
                    shift += 5
                    if byte < 0x20:
                        break
                delta = ~(result >> 1) if (result & 1) else (result >> 1)
                if is_lon:
                    lon += delta
                else:
                    lat += delta

            coordinates.append((lon / factor, lat / factor))

        return coordinates

    def _extract_osrm_payload(
        self,
        route_result: dict[str, Any]
    ) -> tuple[list[tuple[float, float]], float | None, float | None]:
        """
        Normalize different OSRMService response formats into:
        (coordinates[(lon, lat)], distance_m, duration_sec)
        """
        if not isinstance(route_result, dict):
            raise ValueError(f"Unexpected OSRM response type: {type(route_result)}")

        primary = route_result
        if "routes" in route_result and route_result["routes"]:
            primary = route_result["routes"][0]
        elif "matchings" in route_result and route_result["matchings"]:
            primary = route_result["matchings"][0]

        geometry = primary.get("geometry")
        raw_coords: list[Any] = []

        if isinstance(geometry, dict):
            raw_coords = geometry.get("coordinates", [])
        elif isinstance(geometry, list):
            raw_coords = geometry
        elif isinstance(geometry, str):
            stripped = geometry.strip()
            if stripped.startswith("{") or stripped.startswith("["):
                parsed = json.loads(stripped)
                raw_coords = (
                    parsed.get("coordinates", [])
                    if isinstance(parsed, dict)
                    else parsed
                )
            elif stripped:
                raw_coords = self._decode_polyline(stripped)

        if len(raw_coords) < 2:
            raise ValueError(
                f"OSRM returned fewer than 2 coordinates (got {len(raw_coords)}). "
                f"Response keys: {list(primary.keys())}"
            )

        coordinates = [
            (float(coord[0]), float(coord[1]))
            for coord in raw_coords
        ]

        distance_m = primary.get("distance_m")
        if distance_m is None:
            distance_m = primary.get("distance")

        duration_sec = primary.get("duration_sec")
        if duration_sec is None:
            duration_sec = primary.get("duration")

        return (
            coordinates,
            float(distance_m) if distance_m is not None else None,
            float(duration_sec) if duration_sec is not None else None,
        )

    @staticmethod
    def _chunk_waypoints(
        coordinates: list[tuple[float, float]],
        chunk_size: int = settings.MAX_OSRM_WAYPOINTS
    ) -> list[list[tuple[float, float]]]:
        """
        Split long coordinate lists into overlapping chunks so OSRM
        does not reject requests with too many waypoints.
        """
        if len(coordinates) <= chunk_size:
            return [coordinates]

        chunks: list[list[tuple[float, float]]] = []
        step = chunk_size - 1

        for start_idx in range(0, len(coordinates) - 1, step):
            chunk = coordinates[start_idx : start_idx + chunk_size]
            if len(chunk) >= 2:
                chunks.append(chunk)

        return chunks

    async def generate_segment_geometry(
        self,
        points: list[TrackingHistory],
        category: str | None = None
    ) -> tuple[
        list[tuple[float, float]],
        float | None,
        float | None,
        str
    ]:
        raw_coordinates = self.get_coordinates(
            points,
            deduplicate_consecutive=True
        )
        category_label = (category or TrackingRouteStatus.CONTINUOUS.value).upper()

        if len(raw_coordinates) < 2:
            fallback_coords = self.get_coordinates(
                points,
                deduplicate_consecutive=False
            )
            return (
                fallback_coords,
                0.0,
                0.0,
                "STATIONARY_OR_INSUFFICIENT"
            )

        try:
            chunks = self._chunk_waypoints(raw_coordinates)
            merged_coordinates: list[tuple[float, float]] = []
            total_distance_m = 0.0
            total_duration_sec = 0.0
            has_distance = False
            has_duration = False
            method = "OSRM"

            for chunk in chunks:
                route_result = await asyncio.to_thread(
                    self.osrm_service.simple_route,
                    chunk,
                )
                if isawaitable(route_result):
                    route_result = await route_result

                (
                    chunk_coords,
                    chunk_distance_m,
                    chunk_duration_sec
                ) = self._extract_osrm_payload(route_result)

                if isinstance(route_result, dict) and route_result.get("method"):
                    method = route_result["method"]

                if merged_coordinates and merged_coordinates[-1] == chunk_coords[0]:
                    merged_coordinates.extend(chunk_coords[1:])
                else:
                    merged_coordinates.extend(chunk_coords)

                if chunk_distance_m is not None:
                    total_distance_m += chunk_distance_m
                    has_distance = True

                if chunk_duration_sec is not None:
                    total_duration_sec += chunk_duration_sec
                    has_duration = True

            return (
                merged_coordinates,
                total_distance_m if has_distance else None,
                total_duration_sec if has_duration else None,
                method
            )

        except Exception as exc:
            logger.exception(
                "OSRM route generation failed; falling back to raw GPS. "
                "Category=%s, Waypoints=%d, Error=%s",
                category_label,
                len(raw_coordinates),
                exc
            )

            return (
                raw_coordinates,
                None,
                None,
                "RAW_GPS_FALLBACK"
            )
    
    # 8. Suspiciour Client detection around route segment base on delay duration 
    async def _run_suspicious_client_detection(
            self,
            person_id: int,
            visit_date: date,
            route_id: int,
            coordinates: list[tuple[float, float]],
            delay_time_sec: float,
            source_label: str,
            travelMode: str,
        ) -> dict[str, Any] | None:
            if delay_time_sec <= 0 or len(coordinates) < 2:
                return None
    
            try:
                detect_request = SuspiciousClientDetectRequest(
                    personId=person_id,
                    visitDate=visit_date,
                    feature_id=route_id,
                    feature_type="LINESTRING",
                    coordinates=[[lon, lat] for lon, lat in coordinates],
                    delay_time=float(delay_time_sec),
                    travelMode= travelMode,
                )
    
                return await self.suspi_service.detect_and_save(
                    payload=detect_request,
                    # auto_commit=False,
                )
            except Exception as exc:
                logger.exception(
                    "Suspicious client detection failed for %s routeId=%s personTracked=%s: %s",
                    source_label,
                    route_id,
                    person_id,
                    exc,
                )
                return None
            
    async def detect_suspicious_for_updated_route(
        self,
        route: CurrentRoute,
        coordinates: list[tuple[float, float]],
        personTracked: int,
        planDate: date,
    ) -> None:

        actual_sec = route.actual_moving_time_sec or 0.0
        expected_sec = route.expected_moving_time_sec

        if expected_sec is None:
            return

        # Preserve your existing detection threshold.
        delay_diff_sec = actual_sec - expected_sec

        if delay_diff_sec <= 300:
            return

        travel_mode = await self.suspi_repo._get_staff_travel_mode(
            planBy=personTracked,
            planDate=planDate,
        )

        await self._run_suspicious_client_detection(
            person_id=personTracked,
            visit_date=planDate,
            route_id=route.routeId,
            coordinates=coordinates,
            delay_time_sec=float(delay_diff_sec),
            source_label="CONTINUOUS",
            travelMode=travel_mode,
        )