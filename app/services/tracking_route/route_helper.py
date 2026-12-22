from sqlalchemy.ext.asyncio import AsyncSession
from typing import Any
from geoalchemy2.elements import WKTElement
from inspect import isawaitable
from datetime import datetime, timedelta, date, time
from sqlalchemy import select, func
from zoneinfo import ZoneInfo
from pyproj import Geod
import logging
import asyncio
import json

from app.services.tracking_service.tracking_status import calculate_tracking_metrics
from app.models.tracking import TrackingHistory
from app.models.tracking_route import CurrentRoute
from app.core.constants import TrackingRouteStatus, SusipciousCulprit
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
    def __init__(self, db: AsyncSession, profile: str = "driving"):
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
    ) -> tuple[dict[str, Any], list[tuple[float, float]], float | None, float | None]:
        """
        Normalize OSRMService response formats into:
        (geojson_geometry_dict, flat_coords_for_metrics, distance_m, duration_sec)
        """
        if not isinstance(route_result, dict):
            raise ValueError(f"Unexpected OSRM response type: {type(route_result)}")

        primary = route_result
        if "routes" in route_result and route_result["routes"]:
            primary = route_result["routes"][0]
        elif "matchings" in route_result and route_result["matchings"]:
            primary = route_result["matchings"][0]

        geometry = primary.get("geometry")
        geom_type = "LineString"
        raw_coords: list[Any] = []

        if isinstance(geometry, dict):
            geom_type = geometry.get("type", "LineString")
            raw_coords = geometry.get("coordinates", [])
        elif isinstance(geometry, list):
            raw_coords = geometry
        elif isinstance(geometry, str):
            stripped = geometry.strip()
            if stripped.startswith("{") or stripped.startswith("["):
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    geom_type = parsed.get("type", "LineString")
                    raw_coords = parsed.get("coordinates", [])
                else:
                    raw_coords = parsed
            elif stripped:
                raw_coords = self._decode_polyline(stripped)

        if geom_type == "MultiLineString":
            clean_lines = [
                [(float(pt[0]), float(pt[1])) for pt in line if len(pt) >= 2]
                for line in raw_coords
                if len(line) >= 2
            ]
            clean_lines = [line for line in clean_lines if len(line) >= 2]
            if not clean_lines:
                raise ValueError(f"OSRM MultiLineString is empty. Keys: {list(primary.keys())}")

            geom_dict = {"type": "MultiLineString", "coordinates": clean_lines}
            flat_coords = [pt for line in clean_lines for pt in line]
        else:
            flat_coords = [
                (float(coord[0]), float(coord[1]))
                for coord in raw_coords
                if len(coord) >= 2
            ]
            if len(flat_coords) < 2:
                raise ValueError(
                    f"OSRM returned fewer than 2 coordinates (got {len(flat_coords)}). "
                    f"Response keys: {list(primary.keys())}"
                )
            geom_dict = {"type": "LineString", "coordinates": flat_coords}

        distance_m = primary.get("distance_m")
        if distance_m is None:
            distance_m = primary.get("distance")

        duration_sec = primary.get("duration_sec")
        if duration_sec is None:
            duration_sec = primary.get("duration")

        return (
            geom_dict,
            flat_coords,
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

    # ---------------------------------------------------------
    # Helper: Filter Jump points & re-verify with calculate_tracking_metrics
    # ---------------------------------------------------------
    @staticmethod
    def _filter_valid_points_with_metrics(
        points: list[TrackingHistory],
    ) -> list[TrackingHistory]:
        """
        1. Skip points whose existing movement_status is in JUMP_STATUSES
           or whose coordinates are missing.
        2. Recalculate metrics sequentially using calculate_tracking_metrics()
           and drop any point newly classified as a jump.
        """
        valid_points: list[TrackingHistory] = []
        previous_point_dict: dict[str, Any] | None = None

        for point in points:
            if (
                point.trackingLatitude is None
                or point.trackingLongitude is None
            ):
                continue

            existing_status = (point.movement_status or "").upper()
            if existing_status in JUMP_STATUSES:
                continue

            current_point_dict = {
                "trackingLatitude": float(point.trackingLatitude),
                "trackingLongitude": float(point.trackingLongitude),
                "dtTracked": point.dtTracked,
                "trackingAccuracy": point.trackingAccuracy,
                "trackingPointType": point.trackingPointType or "TRACKING",
            }

            metrics = calculate_tracking_metrics(
                previous_point_dict,
                current_point_dict,
            )

            recalculated_status = (metrics.get("movement_status") or "").upper()
            if recalculated_status in JUMP_STATUSES:
                # Jump point ဖြစ်နေရင် previous_point_dict ကို update မလုပ်ဘဲ skip မယ်
                continue

            valid_points.append(point)
            previous_point_dict = current_point_dict

        return valid_points

    # ---------------------------------------------------------
    # New Helper: Split points into CONTINUOUS and JUMP segments
    # based on existing status + calculate_tracking_metrics()
    # ---------------------------------------------------------
    # def split_segments_with_status(
    #     self,
    #     points: list[TrackingHistory],
    # ) -> list[dict[str, Any]]:
    #     """
    #     Example: anchor, A(J), B(N), C(J), D(J), E(N), F(N)
    #     ->
    #     1. [anchor, A] -> JUMP
    #     2. [A, B]      -> CONTINUOUS
    #     3. [B, C]      -> JUMP
    #     4. [C, D]      -> JUMP
    #     5. [D, E, F]   -> CONTINUOUS
    #     """
    #     # Coordinates မပါတဲ့ point တွေကိုပဲ အရင်ဖယ်မယ်
    #     valid_coords_points = [
    #         p for p in points
    #         if p.trackingLatitude is not None and p.trackingLongitude is not None
    #     ]

    #     if len(valid_coords_points) < 2:
    #         return []

    #     max_distance = settings.MAX_ROUTE_DISTANCE_KM * 5000
    #     segments: list[dict[str, Any]] = []

    #     current_points: list[TrackingHistory] = [valid_coords_points[0]]
    #     current_distance = 0.0

    #     def _to_point_dict(p: TrackingHistory) -> dict[str, Any]:
    #         return {
    #             "trackingLatitude": float(p.trackingLatitude),
    #             "trackingLongitude": float(p.trackingLongitude),
    #             "dtTracked": p.dtTracked,
    #             "trackingAccuracy": p.trackingAccuracy,
    #             "trackingPointType": p.trackingPointType or "TRACKING",
    #         }

    #     previous_point_dict = _to_point_dict(valid_coords_points[0])

    #     for point in valid_coords_points[1:]:
    #         current_point_dict = _to_point_dict(point)

    #         existing_status = (point.movement_status or "").upper()
    #         metrics = calculate_tracking_metrics(
    #             previous_point_dict,
    #             current_point_dict,
    #         )
    #         recalculated_status = (metrics.get("movement_status") or "").upper()

    #         is_jump = (
    #             existing_status in JUMP_STATUSES
    #             or recalculated_status in JUMP_STATUSES
    #         )

    #         edge_distance = float(
    #             metrics.get("distance_m")
    #             or point.distance_m
    #             or 0.0
    #         )

    #         if is_jump:
    #             # အရင်က စုထားတဲ့ CONTINUOUS segment ရှိရင် အရင် flush လုပ်မယ်
    #             if len(current_points) >= 2:
    #                 segments.append({
    #                     "status": TrackingRouteStatus.CONTINUOUS.value,
    #                     "points": current_points,
    #                 })

    #             prev_point = current_points[-1]
    #             # JUMP edge တစ်ခုချင်းစီကို သီးသန့် JUMP segment အနေနဲ့ ထည့်မယ် (prev -> point)
    #             segments.append({
    #                 "status": TrackingRouteStatus.JUMP.value,
    #                 "previous_point": prev_point,
    #                 "last_jump_point": point,
    #                 "points": [prev_point, point],
    #             })

    #             # နောက် edge (point -> next) အတွက် continuity မပျက်အောင် ဒီ point ကနေ ပြန်စမယ်
    #             current_points = [point]
    #             current_distance = 0.0
    #         else:
    #             if (
    #                 current_distance + edge_distance > max_distance
    #                 and len(current_points) >= 2
    #             ):
    #                 segments.append({
    #                     "status": TrackingRouteStatus.CONTINUOUS.value,
    #                     "points": current_points,
    #                 })
    #                 current_points = [current_points[-1], point]
    #                 current_distance = edge_distance
    #             else:
    #                 current_points.append(point)
    #                 current_distance += edge_distance

    #         previous_point_dict = current_point_dict

    #     # နောက်ဆုံးကျန်တဲ့ CONTINUOUS segment ကို ထည့်မယ်
    #     if len(current_points) >= 2:
    #         segments.append({
    #             "status": TrackingRouteStatus.CONTINUOUS.value,
    #             "points": current_points,
    #         })

    #     return segments
    def split_segments_with_status(
        self,
        points: list[TrackingHistory],
    ) -> list[dict[str, Any]]:
        """
        A(Normal), B(Jump), C(Normal) ->
        B(Jump) ကို ဖယ်ထုတ်ပြီး [A, C] ကို CONTINUOUS segment အဖြစ် တိုက်ရိုက် ဆက်ပေးပါသည်။
        """
        valid_coords_points = [
            p for p in points
            if p.trackingLatitude is not None and p.trackingLongitude is not None
        ]

        if len(valid_coords_points) < 2:
            return []

        max_distance = settings.MAX_ROUTE_DISTANCE_KM * 1000
        segments: list[dict[str, Any]] = []

        current_points: list[TrackingHistory] = []
        current_distance = 0.0

        def _to_point_dict(p: TrackingHistory) -> dict[str, Any]:
            return {
                "trackingLatitude": float(p.trackingLatitude),
                "trackingLongitude": float(p.trackingLongitude),
                "dtTracked": p.dtTracked,
                "trackingAccuracy": p.trackingAccuracy,
                "trackingPointType": p.trackingPointType or "TRACKING",
            }

        previous_point_dict: dict[str, Any] | None = None

        for point in valid_coords_points:
            existing_status = (point.movement_status or "").upper()
            is_existing_jump = existing_status in JUMP_STATUSES

            # 1. ပထမဆုံး Normal point ကို စရှာမယ်
            if previous_point_dict is None:
                if is_existing_jump:
                    # အစဆုံး point က Jump ဖြစ်နေရင် skip မယ်
                    continue
                current_points = [point]
                previous_point_dict = _to_point_dict(point)
                continue

            current_point_dict = _to_point_dict(point)
            metrics = calculate_tracking_metrics(
                previous_point_dict,
                current_point_dict,
            )
            recalculated_status = (metrics.get("movement_status") or "").upper()

            is_jump = (
                is_existing_jump
                or recalculated_status in JUMP_STATUSES
            )

            if is_jump:
                # 1. A(last normal) -> B(jump) ကို JUMP (curve line) အနေနဲ့ သိမ်းဖို့ ထည့်ပေးမယ်
                if current_points:
                    prev_point = current_points[-1]
                    segments.append({
                        "status": TrackingRouteStatus.JUMP.value,
                        "previous_point": prev_point,
                        "last_jump_point": point,
                        "points": [prev_point, point],
                    })

                # 2. B(Jump) ကို current_points ထဲ မထည့်ဘဲ၊ previous_point_dict ကိုလည်း update မလုပ်ဘဲ ဆက်သွားမယ်
                # ဒါမှ နောက် C(Normal) ရောက်ရင် A -> C ကို CONTINUOUS အဖြစ် တိုက်ရိုက် ဆက်သွားမယ်
                continue

            edge_distance = float(
                metrics.get("distance_m")
                or point.distance_m
                or 0.0
            )

            if (
                current_distance + edge_distance > max_distance
                and len(current_points) >= 2
            ):
                segments.append({
                    "status": TrackingRouteStatus.CONTINUOUS.value,
                    "points": current_points,
                })
                current_points = [current_points[-1], point]
                current_distance = edge_distance
            else:
                current_points.append(point)
                current_distance += edge_distance

            previous_point_dict = current_point_dict

        # နောက်ဆုံးကျန်တဲ့ CONTINUOUS segment ကို ထည့်မယ်
        if len(current_points) >= 2:
            segments.append({
                "status": TrackingRouteStatus.CONTINUOUS.value,
                "points": current_points,
            })

        return segments

    # ---------------------------------------------------------
    # Helper: Fetch last (lon, lat) of the previous saved CurrentRoute in DB
    # ---------------------------------------------------------
    async def get_previous_route_end_coord(
        self,
        personTracked: int,
        planDate: date,
        before_time: datetime,
        # route_status: str = TrackingRouteStatus.CONTINUOUS.value,
    ) -> tuple[float, float] | None:
        start_datetime = datetime.combine(planDate, time.min)

        stmt = (
            select(
                func.ST_AsGeoJSON(CurrentRoute.route_geom).label("route_geojson")
            )
            .where(
                CurrentRoute.personTracked == personTracked,
                # CurrentRoute.routeStatus == route_status,
                CurrentRoute.startTime >= start_datetime,
                CurrentRoute.startTime < before_time,
            )
            .order_by(CurrentRoute.endTime.desc(), CurrentRoute.routeId.desc())
            .limit(1)
        )

        result = await self.db.execute(stmt)
        geojson_str = result.scalar_one_or_none()
        if not geojson_str:
            return None

        geom = json.loads(geojson_str)
        geom_type = geom.get("type")
        coords = geom.get("coordinates") or []
        if not coords:
            return None

        if geom_type == "MultiLineString":
            last_coord = coords[-1][-1]
        else:
            last_coord = coords[-1]
        return (float(last_coord[0]), float(last_coord[1]))

    # ---------------------------------------------------------
    # 3. Generate continuous geometry (Skip if all/almost all points are JUMP)
    # ---------------------------------------------------------
    async def generate_continuous_geometry(
        self,
        points: list[TrackingHistory],
        previous_route_end_coord: tuple[float, float] | None = None,
    ) -> tuple[
        dict[str, Any] | None,
        list[tuple[float, float]],
        float | None,
        float | None,
        str,
    ]:
        valid_points = [
            p for p in points
            if p.trackingLatitude is not None and p.trackingLongitude is not None
        ]

        if len(valid_points) < 2:
            logger.info(
                "Skipping continuous route: insufficient valid points (raw=%d, clean=%d)",
                len(points),
                len(valid_points),
            )
            return None, [], None, None, "SKIPPED_ALL_JUMP_OR_INSUFFICIENT"

        return await self.generate_segment_geometry(
            points=valid_points,
            category=TrackingRouteStatus.CONTINUOUS.value,
            previous_route_end_coord=previous_route_end_coord,
            skip_filter=True,
        )
    # ---------------------------------------------------------
    # 7. Generate segment geometry using Hybrid OSRM + Fixed Start Point
    # ---------------------------------------------------------
    async def generate_segment_geometry(
        self,
        points: list[TrackingHistory],
        category: str | None = None,
        previous_route_end_coord: tuple[float, float] | None = None,
        skip_filter: bool = False,
    ) -> tuple[
        dict[str, Any] | None,
        list[tuple[float, float]],
        float | None,
        float | None,
        str,
    ]:
        category_label = (
            category or TrackingRouteStatus.CONTINUOUS.value
        ).upper()

        clean_points = (
            points
            if skip_filter
            else self._filter_valid_points_with_metrics(points)
        )

        coordinates: list[tuple[float, float]] = []
        accuracies: list[float | None] = []
        timestamps: list[int] = []

        if previous_route_end_coord is not None:
            coordinates.append((
                float(previous_route_end_coord[0]),
                float(previous_route_end_coord[1]),
            ))
            accuracies.append(None)
            timestamps.append(
                int(clean_points[0].dtTracked.timestamp()) if clean_points else 0
            )

        for point in clean_points:
            coord = (
                float(point.trackingLongitude),
                float(point.trackingLatitude),
            )
            if coordinates and coordinates[-1] == coord:
                continue
            coordinates.append(coord)
            accuracies.append(point.trackingAccuracy)
            timestamps.append(int(point.dtTracked.timestamp()))

        if len(coordinates) < 2:
            return None, coordinates, 0.0, 0.0, "STATIONARY_OR_INSUFFICIENT"

        # 2-point segment ဖြစ်ပြီး အကွာအဝေး 1 km ထက်ကျော်နေရင် skip လုပ်မယ်
        if len(coordinates) == 2:
            _, _, straight_dist = GEOD.inv(
                coordinates[0][0], coordinates[0][1],
                coordinates[1][0], coordinates[1][1],
            )
            if straight_dist > 1000.0:
                logger.info(
                    "Skipping 2-point long gap route: straight_dist=%.1fm",
                    straight_dist,
                )
                return None, coordinates, 0.0, 0.0, "RAW_GPS_FALLBACK"

        try:
            if previous_route_end_coord is not None and len(coordinates) >= 3:
                route_coords = coordinates[1:]
                route_accs = accuracies[1:]
                route_ts = timestamps[1:]
            else:
                route_coords = coordinates
                route_accs = accuracies
                route_ts = timestamps

            # simple_route အစား find_hybrid_route ကို ပြန်သုံးပါ
            route_result = await asyncio.to_thread(
                self.osrm_service.find_hybrid_route,
                coordinates=route_coords,
                chunk_size=30,
                accuracies=route_accs,
                timestamps=route_ts,
            )
            if isawaitable(route_result):
                route_result = await route_result

            geom_dict, flat_coords, total_distance_m, total_duration_sec = (
                self._extract_osrm_payload(route_result)
            )

            method = (
                route_result.get("method", "hybrid_anchor_match")
                if isinstance(route_result, dict)
                else "hybrid_anchor_match"
            )

            return geom_dict, flat_coords, total_distance_m, total_duration_sec, method

        except Exception as exc:
            logger.exception(
                "OSRM hybrid route generation failed; falling back to raw GPS. "
                "Category=%s, Waypoints=%d, Error=%s",
                category_label,
                len(coordinates),
                exc,
            )
            return None, coordinates, None, None, "RAW_GPS_FALLBACK"

    # 2b. Extract consecutive jump blocks paired with the preceding normal point
    async def extract_jump_segments(
        self,
        points: list[TrackingHistory],
    ) -> list[dict[str, Any]]:
        """
        Find every jump point or consecutive run of jump points and pair the
        preceding normal point with the last point in that jump run.
        """
        if len(points) < 2:
            return []

        jump_segments: list[dict[str, Any]] = []
        last_normal_point: TrackingHistory | None = None
        current_jump_run: list[TrackingHistory] = []

        def _flush_jump_run() -> None:
            if not current_jump_run or last_normal_point is None:
                current_jump_run.clear()
                return

            last_jump_point = current_jump_run[-1]

            if (
                last_normal_point.trackingLatitude is not None
                and last_normal_point.trackingLongitude is not None
                and last_jump_point.trackingLatitude is not None
                and last_jump_point.trackingLongitude is not None
            ):
                jump_segments.append({
                    "previous_point": last_normal_point,
                    "last_jump_point": last_jump_point,
                    "jump_points": list(current_jump_run),
                    "points": [last_normal_point, *current_jump_run],
                })

            current_jump_run.clear()

        for point in points:
            status = (point.movement_status or "").upper()

            if status in JUMP_STATUSES:
                if (
                    point.trackingLatitude is not None
                    and point.trackingLongitude is not None
                ):
                    current_jump_run.append(point)
                continue

            if current_jump_run:
                _flush_jump_run()

            if (
                point.trackingLatitude is not None
                and point.trackingLongitude is not None
            ):
                last_normal_point = point

        if current_jump_run:
            _flush_jump_run()

        return jump_segments

    # 3b. Generate curved geometry connecting normal point -> last jump point
    async def generate_jump_geometry(
        self,
        previous_point: TrackingHistory,
        last_jump_point: TrackingHistory,
        arc_ratio: float = 0.15,
        curve_points: int = 30,
    ) -> tuple[list[tuple[float, float]], float | None, str]:
        _, _, distance_m = GEOD.inv(
            previous_point.trackingLongitude,
            previous_point.trackingLatitude,
            last_jump_point.trackingLongitude,
            last_jump_point.trackingLatitude,
        )

        if distance_m < 0.01:
            return (
                [
                    (
                        float(previous_point.trackingLongitude),
                        float(previous_point.trackingLatitude),
                    ),
                    (
                        float(last_jump_point.trackingLongitude),
                        float(last_jump_point.trackingLatitude),
                    ),
                ],
                0.0,
                "JUMP_TOO_CLOSE",
            )

        coordinates = await self.create_jump_connector(
            previous_point=previous_point,
            next_point=last_jump_point,
            arc_ratio=arc_ratio,
            curve_points=curve_points,
        )

        return coordinates, float(distance_m), "CURVED_JUMP_CONNECTOR"

    # 4. Detect which CurrentRoute segments need updating (supports CONTINUOUS & JUMP)
    async def get_existing_current_routes(
        self,
        personTracked: int,
        planDate: date,
        route_status: str = TrackingRouteStatus.CONTINUOUS.value,
    ) -> list[CurrentRoute]:

        start_datetime = datetime.combine(planDate, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(CurrentRoute)
            .where(
                CurrentRoute.personTracked == personTracked,
                CurrentRoute.startTime >= start_datetime,
                CurrentRoute.startTime < end_datetime,
                CurrentRoute.routeStatus == route_status,
            )
            .order_by(CurrentRoute.startTime.asc())
        )

        result = await self.db.execute(stmt)

        return list(result.scalars().all())
    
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
                    sourceFeature= SusipciousCulprit.CONTINUOUS_ROUTE,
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