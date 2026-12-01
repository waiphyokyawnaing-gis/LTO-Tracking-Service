# from datetime import date, datetime, time, timedelta
# from zoneinfo import ZoneInfo
# from typing import Any
# from inspect import isawaitable
# import json
# import logging
# import asyncio

# from sqlalchemy import select, delete
# from sqlalchemy.ext.asyncio import AsyncSession
# from geoalchemy2.elements import WKTElement

# from app.models.tracking import TrackingHistory
# from app.models.tracking_route import CurrentRoute, DailyRoute
# from app.route_engines.find_route_service import OSRMService
# from app.services.distance_service import DistanceService
# from app.repositories.tracking_repo.tracking_repository import TrackingRepository
# from app.repositories.route_plan_repo.plan_stop_repository import PlanStopRepository
# from app.repositories.route_repo.route_repo import RouteRepository
# from app.config import settings
# from app.core.constants import (
#     TrackingRouteStatus,
#     TrackingMovementStatus,
# )

# logger = logging.getLogger(__name__)

# MYANMAR_TZ = ZoneInfo("Asia/Yangon")

# # Keep under OSRM's default max-viaroute-size (typically 100)
# MAX_OSRM_WAYPOINTS = 80

# CONTINUOUS_STATUSES = {
#     TrackingMovementStatus.START.value,
#     TrackingMovementStatus.STATIONARY.value,
#     TrackingMovementStatus.WALKING.value,
#     TrackingMovementStatus.URBAN.value,
#     TrackingMovementStatus.HIGHWAY.value,
#     TrackingMovementStatus.FAST.value,
# }

# OFFLINE_STATUSES = {
#     TrackingMovementStatus.OFFLINE.value,
# }

# JUMP_STATUSES = {
#     TrackingMovementStatus.GPS_JUMP.value,
#     TrackingMovementStatus.UNREASONABLE_MOVEMENT.value,
# }

# INACCURATE_STATUSES = {
#     TrackingMovementStatus.GPS_UNRELIABLE.value,
# }


# class RouteService:

#     def __init__(self, db: AsyncSession):
#         self.db = db
#         self.osrm_service = OSRMService()
#         self.distance_service = DistanceService()
#         self.tracking_repo = TrackingRepository(db)
#         self.plan_stop_repo = PlanStopRepository(db)
#         self.route_repo = RouteRepository(self.db)

#     # =========================================================
#     # 1. UPDATE HISTORY DISTANCE_M
#     # =========================================================

#     async def update_history_distances(
#         self,
#         points: list[TrackingHistory]
#     ) -> None:
#         """
#         Calculate Haversine distance for every point from
#         its immediately previous point.
#         First point of the day = 0 meters.
#         """
#         if not points:
#             return

#         previous_point = None
#         now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)

#         for point in points:
#             if previous_point is None:
#                 point.distance_m = 0.0
#             else:
#                 point.distance_m = self.distance_service.haversine_meters(
#                     previous_point.trackingLatitude,
#                     previous_point.trackingLongitude,
#                     point.trackingLatitude,
#                     point.trackingLongitude
#                 )

#             point.updatedAt = now
#             previous_point = point

#         await self.db.flush()

#     # =========================================================
#     # 2. MOVEMENT CATEGORY
#     # =========================================================

#     @staticmethod
#     def get_route_category(
#         movement_status: str | None
#     ) -> str:
#         status = (movement_status or "").upper()

#         if status in CONTINUOUS_STATUSES:
#             return TrackingRouteStatus.CONTINUOUS.value

#         if status in OFFLINE_STATUSES:
#             return TrackingRouteStatus.OFFLINE.value

#         if status in JUMP_STATUSES:
#             return TrackingRouteStatus.JUMP.value

#         # Unknown or NULL status is treated as suspicious
#         return TrackingRouteStatus.JUMP.value

#     # =========================================================
#     # 3. SPLIT TRACKING POINTS INTO ROUTE SEGMENTS
#     # =========================================================

#     def split_tracking_segments(
#         self,
#         points: list[TrackingHistory]
#     ) -> list[dict[str, Any]]:
#         """
#         Split routes by movement category and MAX_ROUTE_DISTANCE_KM.
#         The last point of each segment is reused as the first point
#         of the next segment.
#         """
#         if len(points) < 2:
#             return []

#         segments: list[dict[str, Any]] = []
#         current_points = [points[0]]
#         current_category: str | None = None
#         current_distance_m = 0.0

#         for current_point in points[1:]:
#             previous_point = current_points[-1]
#             category = self.get_route_category(current_point.movement_status)
#             edge_distance_m = current_point.distance_m or 0.0

#             if current_category is None:
#                 current_category = category

#             # Category changes
#             if category != current_category:
#                 if len(current_points) >= 2:
#                     segments.append({
#                         "category": current_category,
#                         "points": current_points
#                     })

#                 current_points = [previous_point, current_point]
#                 current_category = category
#                 current_distance_m = edge_distance_m
#                 continue

#             # Split continuous segment after MAX_ROUTE_DISTANCE_KM
#             if (
#                 category == TrackingRouteStatus.CONTINUOUS.value
#                 and current_distance_m + edge_distance_m
#                 > settings.MAX_ROUTE_DISTANCE_KM * 1000
#             ):
#                 if len(current_points) >= 2:
#                     segments.append({
#                         "category": current_category,
#                         "points": current_points
#                     })

#                 current_points = [previous_point, current_point]
#                 current_distance_m = edge_distance_m
#                 continue

#             current_points.append(current_point)
#             current_distance_m += edge_distance_m

#         if len(current_points) >= 2:
#             segments.append({
#                 "category": current_category,
#                 "points": current_points
#             })

#         return segments

#     # =========================================================
#     # 4. GET & CLEAN RAW GPS COORDINATES
#     # =========================================================

#     @staticmethod
#     def get_coordinates(
#         points: list[TrackingHistory],
#         deduplicate_consecutive: bool = True
#     ) -> list[tuple[float, float]]:
#         coords: list[tuple[float, float]] = []

#         for point in points:
#             if (
#                 point.trackingLongitude is None
#                 or point.trackingLatitude is None
#             ):
#                 continue

#             coord = (
#                 float(point.trackingLongitude),
#                 float(point.trackingLatitude),
#             )

#             if deduplicate_consecutive and coords and coords[-1] == coord:
#                 continue

#             coords.append(coord)

#         return coords

#     # =========================================================
#     # 5. PARSE & CHUNK OSRM GEOMETRY
#     # =========================================================

#     @staticmethod
#     def _decode_polyline(
#         encoded: str,
#         precision: int = 5
#     ) -> list[tuple[float, float]]:
#         """
#         Decode an OSRM/Google encoded polyline string into (lon, lat) tuples.
#         """
#         coordinates: list[tuple[float, float]] = []
#         index = 0
#         lat = 0
#         lon = 0
#         factor = 10 ** precision

#         while index < len(encoded):
#             for is_lon in (False, True):
#                 shift = 0
#                 result = 0
#                 while True:
#                     byte = ord(encoded[index]) - 63
#                     index += 1
#                     result |= (byte & 0x1F) << shift
#                     shift += 5
#                     if byte < 0x20:
#                         break
#                 delta = ~(result >> 1) if (result & 1) else (result >> 1)
#                 if is_lon:
#                     lon += delta
#                 else:
#                     lat += delta

#             coordinates.append((lon / factor, lat / factor))

#         return coordinates

#     def _extract_osrm_payload(
#         self,
#         route_result: dict[str, Any]
#     ) -> tuple[list[tuple[float, float]], float | None, float | None]:
#         """
#         Normalize different OSRMService response formats into:
#         (coordinates[(lon, lat)], distance_m, duration_sec)
#         """
#         if not isinstance(route_result, dict):
#             raise ValueError(f"Unexpected OSRM response type: {type(route_result)}")

#         # Handle raw OSRM response wrapper if OSRMService returns full JSON
#         primary = route_result
#         if "routes" in route_result and route_result["routes"]:
#             primary = route_result["routes"][0]
#         elif "matchings" in route_result and route_result["matchings"]:
#             primary = route_result["matchings"][0]

#         geometry = primary.get("geometry")
#         raw_coords: list[Any] = []

#         if isinstance(geometry, dict):
#             raw_coords = geometry.get("coordinates", [])
#         elif isinstance(geometry, list):
#             raw_coords = geometry
#         elif isinstance(geometry, str):
#             stripped = geometry.strip()
#             if stripped.startswith("{") or stripped.startswith("["):
#                 parsed = json.loads(stripped)
#                 raw_coords = (
#                     parsed.get("coordinates", [])
#                     if isinstance(parsed, dict)
#                     else parsed
#                 )
#             elif stripped:
#                 raw_coords = self._decode_polyline(stripped)

#         if len(raw_coords) < 2:
#             raise ValueError(
#                 f"OSRM returned fewer than 2 coordinates (got {len(raw_coords)}). "
#                 f"Response keys: {list(primary.keys())}"
#             )

#         coordinates = [
#             (float(coord[0]), float(coord[1]))
#             for coord in raw_coords
#         ]

#         distance_m = primary.get("distance_m")
#         if distance_m is None:
#             distance_m = primary.get("distance")

#         duration_sec = primary.get("duration_sec")
#         if duration_sec is None:
#             duration_sec = primary.get("duration")

#         return (
#             coordinates,
#             float(distance_m) if distance_m is not None else None,
#             float(duration_sec) if duration_sec is not None else None,
#         )

#     @staticmethod
#     def _chunk_waypoints(
#         coordinates: list[tuple[float, float]],
#         chunk_size: int = MAX_OSRM_WAYPOINTS
#     ) -> list[list[tuple[float, float]]]:
#         """
#         Split long coordinate lists into overlapping chunks so OSRM
#         does not reject requests with too many waypoints.
#         """
#         if len(coordinates) <= chunk_size:
#             return [coordinates]

#         chunks: list[list[tuple[float, float]]] = []
#         step = chunk_size - 1  # Overlap 1 point to keep road path continuous

#         for start_idx in range(0, len(coordinates) - 1, step):
#             chunk = coordinates[start_idx : start_idx + chunk_size]
#             if len(chunk) >= 2:
#                 chunks.append(chunk)

#         return chunks

#     async def generate_segment_geometry(
#         self,
#         points: list[TrackingHistory],
#         category: str | None = None
#     ) -> tuple[
#         list[tuple[float, float]],
#         float | None,
#         float | None,
#         str
#     ]:
#         raw_coordinates = self.get_coordinates(
#             points,
#             deduplicate_consecutive=True
#         )
#         category_label = (category or "FULL_DAY").upper()

#         if len(raw_coordinates) < 2:
#             fallback_coords = self.get_coordinates(
#                 points,
#                 deduplicate_consecutive=False
#             )
#             return (
#                 fallback_coords,
#                 0.0,
#                 0.0,
#                 "STATIONARY_OR_INSUFFICIENT"
#             )

#         try:
#             chunks = self._chunk_waypoints(raw_coordinates)
#             merged_coordinates: list[tuple[float, float]] = []
#             total_distance_m = 0.0
#             total_duration_sec = 0.0
#             has_distance = False
#             has_duration = False
#             method = "OSRM"

#             for chunk in chunks:
#                 route_result = self.osrm_service.find_route(chunk)
#                 if isawaitable(route_result):
#                     route_result = await route_result

#                 (
#                     chunk_coords,
#                     chunk_distance_m,
#                     chunk_duration_sec
#                 ) = self._extract_osrm_payload(route_result)

#                 if isinstance(route_result, dict) and route_result.get("method"):
#                     method = route_result["method"]

#                 # Avoid duplicating the shared boundary vertex between chunks
#                 if merged_coordinates and merged_coordinates[-1] == chunk_coords[0]:
#                     merged_coordinates.extend(chunk_coords[1:])
#                 else:
#                     merged_coordinates.extend(chunk_coords)

#                 if chunk_distance_m is not None:
#                     total_distance_m += chunk_distance_m
#                     has_distance = True

#                 if chunk_duration_sec is not None:
#                     total_duration_sec += chunk_duration_sec
#                     has_duration = True

#             return (
#                 merged_coordinates,
#                 total_distance_m if has_distance else None,
#                 total_duration_sec if has_duration else None,
#                 method
#             )

#         except Exception as exc:
#             logger.exception(
#                 "OSRM route generation failed; falling back to raw GPS. "
#                 "Category=%s, Waypoints=%d, Error=%s",
#                 category_label,
#                 len(raw_coordinates),
#                 exc
#             )

#             return (
#                 raw_coordinates,
#                 None,
#                 None,
#                 "RAW_GPS_FALLBACK"
#             )

#     # =========================================================
#     # 6. CREATE LINESTRING
#     # =========================================================

#     @staticmethod
#     def create_linestring(
#         coordinates: list[tuple[float, float]]
#     ) -> WKTElement | None:
#         if len(coordinates) < 2:
#             return None

#         coordinate_text = ", ".join(
#             f"{lon} {lat}"
#             for lon, lat in coordinates
#         )

#         return WKTElement(
#             f"LINESTRING({coordinate_text})",
#             srid=4326
#         )

#     # =========================================================
#     # 7. CALCULATE ROUTE METRICS
#     # =========================================================

#     def calculate_segment_metrics(
#         self,
#         points: list[TrackingHistory],
#         osrm_distance_m: float | None,
#         osrm_duration_sec: float | None
#     ) -> dict[str, float | None]:
#         # Prefer OSRM road distance; fallback to Haversine sum only if OSRM failed
#         if osrm_distance_m is not None:
#             distance_m = osrm_distance_m
#         else:
#             distance_m = sum(
#                 point.distance_m or 0.0
#                 for point in points[1:]
#             )

#         actual_moving_time_sec = sum(
#             max(point.duration_sec or 0, 0)
#             for point in points[1:]
#         )

#         average_speed_kmh = None
#         if actual_moving_time_sec > 0:
#             average_speed_kmh = (distance_m / actual_moving_time_sec) * 3.6

#         return {
#             "distance_m": distance_m,
#             "actual_moving_time_sec": actual_moving_time_sec,
#             "expected_moving_time_sec": osrm_duration_sec,
#             "average_speed_kmh": average_speed_kmh
#         }

#     # =========================================================
#     # 8. SAVE ROUTE SEGMENT
#     # =========================================================

#     async def save_route_segment(
#         self,
#         routePlanId: int | None,
#         personTracked: int,
#         segment: dict[str, Any]
#     ) -> DailyRoute | None:
#         category = segment["category"]
#         points = segment["points"]

#         if len(points) < 2:
#             return None

#         (
#             coordinates,
#             osrm_distance_m,
#             osrm_duration_sec,
#             method
#         ) = await self.generate_segment_geometry(
#             points,
#             category
#         )

#         route_geom = self.create_linestring(coordinates)
#         if route_geom is None:
#             return None

#         metrics = self.calculate_segment_metrics(
#             points,
#             osrm_distance_m,
#             osrm_duration_sec
#         )

#         now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)

#         route = DailyRoute(
#             routePlanId=routePlanId,
#             personTracked=personTracked,
#             routeStatus=category,
#             startTime=points[0].dtTracked,
#             endTime=points[-1].dtTracked,
#             startTrackingId=points[0].trackingId,
#             endTrackingId=points[-1].trackingId,
#             distance_m=metrics["distance_m"],
#             actual_moving_time_sec=metrics["actual_moving_time_sec"],
#             expected_moving_time_sec=metrics["expected_moving_time_sec"],
#             average_speed_kmh=metrics["average_speed_kmh"],
#             trackingPointCount=len(points),
#             dtCreated=now,
#             updatedAt=now,
#             route_geom=route_geom
#         )

#         self.db.add(route)
#         return route

#     # =========================================================
#     # 9. GENERATE DAILY ROUTES FOR ONE EMPLOYEE
#     # =========================================================

#     async def generate_daily_routes(
#         self,
#         personTracked: int,
#         planDate: date
#     ) -> dict[str, Any]:
#         points = await self.tracking_repo.get_histories_by_daily_route(
#             personTracked,
#             planDate
#         )

#         if len(points) < 2:
#             return {
#                 "status": "skipped",
#                 "personTracked": personTracked,
#                 "planDate": str(planDate),
#                 "message": "Not enough tracking points."
#             }

#         await self.update_history_distances(points)

#         routePlanId = await self.plan_stop_repo.get_route_plan_id(
#             personTracked,
#             planDate
#         )

#         if routePlanId is None:
#             logger.info(
#                 "No route plan found for employee %s on %s. "
#                 "Generating route from tracking history.",
#                 personTracked,
#                 planDate
#             )

#         segments = self.split_tracking_segments(points)
#         created_routes: list[DailyRoute] = []

#         for segment in segments:
#             route = await self.save_route_segment(
#                 routePlanId=routePlanId,
#                 personTracked=personTracked,
#                 segment=segment
#             )
#             if route is not None:
#                 created_routes.append(route)

#         await self.db.flush()

#         return {
#             "status": "success",
#             "personTracked": personTracked,
#             "planDate": str(planDate),
#             "routePlanId": routePlanId,
#             "trackingPointCount": len(points),
#             "segmentCount": len(created_routes),
#             "segments": [
#                 {
#                     "routeStatus": route.routeStatus,
#                     "startTime": str(route.startTime),
#                     "endTime": str(route.endTime),
#                     "startTrackingId": route.startTrackingId,
#                     "endTrackingId": route.endTrackingId,
#                     "distance_m": route.distance_m,
#                     "expected_moving_time_sec": route.expected_moving_time_sec,
#                     "trackingPointCount": route.trackingPointCount
#                 }
#                 for route in created_routes
#             ]
#         }

#     # =========================================================
#     # 10. GENERATE DAILY ROUTES FOR ALL EMPLOYEES
#     # =========================================================

#     async def generate_all_daily_routes(
#         self,
#         planDate: date
#     ) -> dict[str, Any]:
#         start_datetime = datetime.combine(planDate, time.min)
#         end_datetime = start_datetime + timedelta(days=1)

#         stmt = (
#             select(TrackingHistory.personTracked)
#             .where(
#                 TrackingHistory.dtTracked >= start_datetime,
#                 TrackingHistory.dtTracked < end_datetime,
#             )
#             .distinct()
#         )

#         result = await self.db.execute(stmt)
#         person_ids = result.scalars().all()

#         results = []

#         for person_id in person_ids:
#             try:
#                 person_result = await self.generate_daily_routes(
#                     personTracked=person_id,
#                     planDate=planDate
#                 )
#                 await self.db.commit()
#                 results.append(person_result)

#             except Exception as exc:
#                 await self.db.rollback()
#                 results.append({
#                     "status": "error",
#                     "personTracked": person_id,
#                     "planDate": str(planDate),
#                     "message": str(exc)
#                 })

#         return {
#             "status": "completed",
#             "planDate": str(planDate),
#             "employeeCount": len(person_ids),
#             "successCount": sum(
#                 1 for item in results
#                 if item["status"] == "success"
#             ),
#             "results": results
#         }

#     # =========================================================
#     # 11. CURRENT ROUTE SEGMENT
#     # =========================================================

#     async def save_current_route(
#         self,
#         routePlanId: int | None,
#         personTracked: int,
#         points: list[TrackingHistory]
#     ) -> tuple[CurrentRoute, str] | None:
#         if not points or len(points) < 2:
#             return None

#         (
#             coordinates,
#             osrm_distance_m,
#             osrm_duration_sec,
#             method
#         ) = await self.generate_segment_geometry(
#             points,
#             category=None
#         )

#         if not coordinates:
#             return None

#         route_geom = self.create_linestring(coordinates)
#         if route_geom is None:
#             return None

#         metrics = self.calculate_segment_metrics(
#             points,
#             osrm_distance_m,
#             osrm_duration_sec
#         )

#         now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)
#         start_time = points[0].dtTracked
#         end_time = points[-1].dtTracked
#         plan_date = start_time.date()

#         existing_route = await self.route_repo.get_daily_route(
#             personTracked,
#             plan_date
#         )

#         route_data = {
#             "routePlanId": routePlanId,
#             "personTracked": personTracked,
#             "startTime": start_time,
#             "endTime": end_time,
#             "startTrackingId": points[0].trackingId,
#             "endTrackingId": points[-1].trackingId,
#             "distance_m": metrics["distance_m"],
#             "actual_moving_time_sec": metrics["actual_moving_time_sec"],
#             "expected_moving_time_sec": metrics["expected_moving_time_sec"],
#             "average_speed_kmh": metrics["average_speed_kmh"],
#             "trackingPointCount": len(points),
#             "route_geom": route_geom,
#             "updatedAt": now
#         }

#         if existing_route:
#             for key, value in route_data.items():
#                 setattr(existing_route, key, value)
#             route = existing_route
#             action = "updated"
#         else:
#             route_data["dtCreated"] = now
#             route = CurrentRoute(**route_data)
#             self.db.add(route)
#             action = "created"

#         await self.db.flush()
#         return route, action

#     async def generate_current_routes(
#         self,
#         personTracked: int,
#         planDate: date
#     ) -> dict[str, Any]:
#         points = await self.tracking_repo.get_histories_by_daily_route(
#             personTracked,
#             planDate
#         )

#         if not points or len(points) < 2:
#             return {
#                 "status": "skipped",
#                 "reason": "Insufficient tracking points",
#                 "personTracked": personTracked,
#                 "trackingPointCount": len(points) if points else 0
#             }

#         await self.update_history_distances(points)

#         routePlanId = await self.plan_stop_repo.get_route_plan_id(
#             personTracked,
#             planDate
#         )

#         result = await self.save_current_route(
#             routePlanId=routePlanId,
#             personTracked=personTracked,
#             points=points
#         )

#         if result is None:
#             return {
#                 "status": "skipped",
#                 "reason": "Unable to generate route geometry",
#                 "personTracked": personTracked
#             }

#         route, action = result

#         return {
#             "status": "success",
#             "action": action,
#             "personTracked": personTracked,
#             "routeId": route.routeId,
#             "routePlanId": route.routePlanId,
#             "startTime": route.startTime,
#             "endTime": route.endTime,
#             "distance_m": route.distance_m,
#             "expected_moving_time_sec": route.expected_moving_time_sec,
#             "trackingPointCount": route.trackingPointCount
#         }

#     async def generate_all_current_routes(
#         self,
#         planDate: date
#     ) -> dict[str, Any]:
#         start_datetime = datetime.combine(planDate, time.min)
#         end_datetime = start_datetime + timedelta(days=1)

#         stmt = (
#             select(TrackingHistory.personTracked)
#             .where(
#                 TrackingHistory.dtTracked >= start_datetime,
#                 TrackingHistory.dtTracked < end_datetime,
#             )
#             .distinct()
#         )

#         result = await self.db.execute(stmt)
#         person_ids = result.scalars().all()

#         results = []

#         for person_id in person_ids:
#             try:
#                 person_result = await self.generate_current_routes(
#                     personTracked=person_id,
#                     planDate=planDate,
#                 )
#                 await self.db.commit()
#                 results.append(person_result)

#             except Exception as exc:
#                 await self.db.rollback()
#                 results.append({
#                     "status": "error",
#                     "personTracked": person_id,
#                     "planDate": str(planDate),
#                     "message": str(exc),
#                 })

#         success_count = sum(
#             1 for item in results
#             if item.get("status") == "success"
#         )
#         error_count = len(results) - success_count

#         return {
#             "status": "completed",
#             "planDate": str(planDate),
#             "employeeCount": len(person_ids),
#             "successCount": success_count,
#             "errorCount": error_count,
#             "results": results,
#         }

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from typing import Any
from inspect import isawaitable
import json
import logging
import asyncio
import json

from sqlalchemy import select, delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from geoalchemy2.elements import WKTElement

from app.models.tracking import TrackingHistory
from app.models.tracking_route import CurrentRoute, DailyRoute
from app.route_engines.find_route_service import OSRMService
from app.services.distance_service import DistanceService
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.repositories.route_plan_repo.plan_stop_repository import PlanStopRepository
from app.repositories.route_repo.route_repo import RouteRepository
from app.config import settings
from app.core.constants import (
    TrackingRouteStatus,
    TrackingMovementStatus,
)

from app.schemas.tracking_route import (
    CurrentRouteItem,
    CurrentRouteSummaryResponse,
)



logger = logging.getLogger(__name__)

MYANMAR_TZ = ZoneInfo("Asia/Yangon")

# Keep under OSRM's default max-viaroute-size (typically 100)
MAX_OSRM_WAYPOINTS = 80

CONTINUOUS_STATUSES = {
    TrackingMovementStatus.START.value,
    TrackingMovementStatus.STATIONARY.value,
    TrackingMovementStatus.WALKING.value,
    TrackingMovementStatus.URBAN.value,
    TrackingMovementStatus.HIGHWAY.value,
    TrackingMovementStatus.FAST.value,
}

OFFLINE_STATUSES = {
    TrackingMovementStatus.OFFLINE.value,
}

JUMP_STATUSES = {
    TrackingMovementStatus.GPS_JUMP.value,
    TrackingMovementStatus.GPS_UNRELIABLE.value,
    TrackingMovementStatus.UNREASONABLE_MOVEMENT.value,
}

def merge_route_geometries(geometries: list[dict]) -> dict | None:
        merged_coordinates = []

        for geom in geometries:
            if not geom:
                continue

            geom_type = geom.get("type")
            coordinates = geom.get("coordinates", [])

            if geom_type == "LineString":
                if len(coordinates) >= 2:
                    merged_coordinates.append(coordinates)

            elif geom_type == "MultiLineString":
                for line in coordinates:
                    if len(line) >= 2:
                        merged_coordinates.append(line)

        if not merged_coordinates:
            return None

        return {
            "type": "MultiLineString",
            "coordinates": merged_coordinates,
        }

def aggregate_route_group(
        routes: list[CurrentRouteItem],
        status: str,
    ) -> CurrentRouteItem | None:

        if not routes:
            return None

        routes = sorted(
            routes,
            key=lambda r: r.startTime or datetime.min
        )

        total_distance = sum(r.distance_m or 0 for r in routes)

        actual_time = sum(
            r.actual_moving_time_sec or 0 for r in routes
        )

        expected_time = sum(
            r.expected_moving_time_sec or 0 for r in routes
        )

        point_count = sum(
            r.trackingPointCount or 0 for r in routes
        )

        average_speed = (
            round(total_distance / actual_time * 3.6, 2)
            if actual_time > 0
            else None
        )

        start_time = min(
            (r.startTime for r in routes if r.startTime),
            default=None,
        )

        end_time = max(
            (r.endTime for r in routes if r.endTime),
            default=None,
        )

        geometries = [
            r.route_geom for r in routes if r.route_geom
        ]

        merged_geometry = merge_route_geometries(geometries)

        return CurrentRouteItem(
            routeId=routes[0].routeId,
            routeIds=[r.routeId for r in routes],
            routeCount=len(routes),

            routePlanId=routes[0].routePlanId,
            personTracked=routes[0].personTracked,
            routeStatus=status,

            startTime=start_time,
            endTime=end_time,

            startTrackingId=routes[0].startTrackingId,
            endTrackingId=routes[-1].endTrackingId,

            distance_m=round(total_distance, 2),
            actual_moving_time_sec=round(actual_time, 2),
            expected_moving_time_sec=round(expected_time, 2),

            average_speed_kmh=average_speed,
            trackingPointCount=point_count,

            dtCreated=min(
                (r.dtCreated for r in routes if r.dtCreated),
                default=None,
            ),

            updatedAt=max(
                (r.updatedAt for r in routes if r.updatedAt),
                default=None,
            ),

            route_geom=merged_geometry,
        )   


class RouteService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.osrm_service = OSRMService()
        self.distance_service = DistanceService()
        self.tracking_repo = TrackingRepository(db)
        self.plan_stop_repo = PlanStopRepository(db)
        self.route_repo = RouteRepository(self.db)

    # =========================================================
    # 1. UPDATE HISTORY DISTANCE_M
    # =========================================================

    async def update_history_distances(
        self,
        points: list[TrackingHistory]
    ) -> None:
        """
        Calculate Haversine distance for every point from
        its immediately previous point.
        First point of the day = 0 meters.
        """
        if not points:
            return

        previous_point = None
        now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)

        for point in points:
            if previous_point is None:
                point.distance_m = 0.0
            else:
                point.distance_m = self.distance_service.haversine_meters(
                    previous_point.trackingLatitude,
                    previous_point.trackingLongitude,
                    point.trackingLatitude,
                    point.trackingLongitude
                )

            point.updatedAt = now
            previous_point = point

        await self.db.flush()

    # =========================================================
    # 2. MOVEMENT CATEGORY
    # =========================================================

    @staticmethod
    def get_route_category(
        movement_status: str | None
    ) -> str:
        status = (movement_status or "").upper()

        if status in CONTINUOUS_STATUSES:
            return TrackingRouteStatus.CONTINUOUS.value

        if status in OFFLINE_STATUSES:
            return TrackingRouteStatus.OFFLINE.value

        if status in JUMP_STATUSES:
            return TrackingRouteStatus.JUMP.value

        # Unknown or NULL status is treated as jump/suspicious
        return TrackingRouteStatus.JUMP.value

    # =========================================================
    # 3. SPLIT TRACKING POINTS INTO ROUTE SEGMENTS (DAILY)
    # =========================================================

    def split_tracking_segments(
        self,
        points: list[TrackingHistory]
    ) -> list[dict[str, Any]]:
        """
        Split routes by movement category and MAX_ROUTE_DISTANCE_KM.
        The last point of each segment is reused as the first point
        of the next segment.
        """
        if len(points) < 2:
            return []

        segments: list[dict[str, Any]] = []
        current_points = [points[0]]
        current_category: str | None = None
        current_distance_m = 0.0

        for current_point in points[1:]:
            previous_point = current_points[-1]
            category = self.get_route_category(current_point.movement_status)
            edge_distance_m = current_point.distance_m or 0.0

            if current_category is None:
                current_category = category

            # Category changes
            if category != current_category:
                if len(current_points) >= 2:
                    segments.append({
                        "category": current_category,
                        "points": current_points
                    })

                current_points = [previous_point, current_point]
                current_category = category
                current_distance_m = edge_distance_m
                continue

            # Split continuous segment after MAX_ROUTE_DISTANCE_KM
            if (
                category == TrackingRouteStatus.CONTINUOUS.value
                and current_distance_m + edge_distance_m
                > settings.MAX_ROUTE_DISTANCE_KM * 1000
            ):
                if len(current_points) >= 2:
                    segments.append({
                        "category": current_category,
                        "points": current_points
                    })

                current_points = [previous_point, current_point]
                current_distance_m = edge_distance_m
                continue

            current_points.append(current_point)
            current_distance_m += edge_distance_m

        if len(current_points) >= 2:
            segments.append({
                "category": current_category,
                "points": current_points
            })

        return segments

    # =========================================================
    # 3B. EXTRACT OFFLINE & JUMP SEGMENTS (WITH PREVIOUS POINT)
    # =========================================================

    def extract_offline_and_jump_segments(
        self,
        points: list[TrackingHistory]
    ) -> list[dict[str, Any]]:
        """
        Extract OFFLINE and JUMP route segments.
        When an OFFLINE or JUMP point is detected, include its immediately
        previous point and group all consecutive points of the same category.

        Example:
        - 1. URB, 2. WLK, 3. OFL -> [2, 3] (OFFLINE)
        - 1. URB, 2. WLK, 3. OFL, 4. OFL, 5. OFL, 6. WLK -> [2, 3, 4, 5] (OFFLINE)
        - Same rule applies to JUMP (GPS_JUMP, GPS_UNRELIABLE, UNREASONABLE_MOVEMENT).
        """
        if len(points) < 2:
            return []

        target_categories = {
            TrackingRouteStatus.OFFLINE.value,
            TrackingRouteStatus.JUMP.value,
        }

        segments: list[dict[str, Any]] = []
        active_category: str | None = None
        active_points: list[TrackingHistory] = []

        for idx, point in enumerate(points):
            category = self.get_route_category(point.movement_status)

            if category in target_categories:
                if active_category == category:
                    active_points.append(point)
                else:
                    if active_category is not None and len(active_points) >= 2:
                        segments.append({
                            "category": active_category,
                            "points": active_points,
                        })

                    active_category = category
                    active_points = [points[idx - 1], point] if idx > 0 else [point]
            else:
                if active_category is not None and len(active_points) >= 2:
                    segments.append({
                        "category": active_category,
                        "points": active_points,
                    })
                active_category = None
                active_points = []

        if active_category is not None and len(active_points) >= 2:
            segments.append({
                "category": active_category,
                "points": active_points,
            })

        return segments

    # =========================================================
    # 4. GET & CLEAN RAW GPS COORDINATES
    # =========================================================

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

    # =========================================================
    # 5. PARSE & CHUNK OSRM GEOMETRY
    # =========================================================

    @staticmethod
    def _decode_polyline(
        encoded: str,
        precision: int = 5
    ) -> list[tuple[float, float]]:
        """
        Decode an OSRM/Google encoded polyline string into (lon, lat) tuples.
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
        chunk_size: int = MAX_OSRM_WAYPOINTS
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
                    self.osrm_service.find_route,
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

    # =========================================================
    # 6. CREATE LINESTRING
    # =========================================================

    @staticmethod
    def create_linestring(
        coordinates: list[tuple[float, float]]
    ) -> WKTElement | None:
        if len(coordinates) < 2:
            return None

        coordinate_text = ", ".join(
            f"{lon} {lat}"
            for lon, lat in coordinates
        )

        return WKTElement(
            f"LINESTRING({coordinate_text})",
            srid=4326
        )

    # =========================================================
    # 7. CALCULATE ROUTE METRICS
    # =========================================================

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

    # =========================================================
    # 8. SAVE DAILY ROUTE SEGMENT
    # =========================================================

    async def save_route_segment(
        self,
        routePlanId: int | None,
        personTracked: int,
        segment: dict[str, Any]
    ) -> DailyRoute | None:
        category = segment["category"]
        points = segment["points"]

        if len(points) < 2:
            return None

        (
            coordinates,
            osrm_distance_m,
            osrm_duration_sec,
            method
        ) = await self.generate_segment_geometry(
            points,
            category
        )

        route_geom = self.create_linestring(coordinates)
        if route_geom is None:
            return None

        metrics = self.calculate_segment_metrics(
            points,
            osrm_distance_m,
            osrm_duration_sec
        )

        now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)

        route = DailyRoute(
            routePlanId=routePlanId,
            personTracked=personTracked,
            routeStatus=category,
            startTime=points[0].dtTracked,
            endTime=points[-1].dtTracked,
            startTrackingId=points[0].trackingId,
            endTrackingId=points[-1].trackingId,
            distance_m=metrics["distance_m"],
            actual_moving_time_sec=metrics["actual_moving_time_sec"],
            expected_moving_time_sec=metrics["expected_moving_time_sec"],
            average_speed_kmh=metrics["average_speed_kmh"],
            trackingPointCount=len(points),
            dtCreated=now,
            updatedAt=now,
            route_geom=route_geom
        )

        self.db.add(route)
        return route

    # =========================================================
    # 9. GENERATE DAILY ROUTES FOR ONE EMPLOYEE
    # =========================================================

    async def generate_daily_routes(
        self,
        personTracked: int,
        planDate: date
    ) -> dict[str, Any]:
        points = await self.tracking_repo.get_histories_by_daily_route(
            personTracked,
            planDate
        )

        if len(points) < 2:
            return {
                "status": "skipped",
                "personTracked": personTracked,
                "planDate": str(planDate),
                "message": "Not enough tracking points."
            }

        await self.update_history_distances(points)

        routePlanId = await self.plan_stop_repo.get_route_plan_id(
            personTracked,
            planDate
        )

        if routePlanId is None:
            logger.info(
                "No route plan found for employee %s on %s. "
                "Generating route from tracking history.",
                personTracked,
                planDate
            )

        segments = self.split_tracking_segments(points)
        created_routes: list[DailyRoute] = []

        for segment in segments:
            route = await self.save_route_segment(
                routePlanId=routePlanId,
                personTracked=personTracked,
                segment=segment
            )
            if route is not None:
                created_routes.append(route)

        await self.db.flush()

        return {
            "status": "success",
            "personTracked": personTracked,
            "planDate": str(planDate),
            "routePlanId": routePlanId,
            "trackingPointCount": len(points),
            "segmentCount": len(created_routes),
            "segments": [
                {
                    "routeStatus": route.routeStatus,
                    "startTime": str(route.startTime),
                    "endTime": str(route.endTime),
                    "startTrackingId": route.startTrackingId,
                    "endTrackingId": route.endTrackingId,
                    "distance_m": route.distance_m,
                    "expected_moving_time_sec": route.expected_moving_time_sec,
                    "trackingPointCount": route.trackingPointCount
                }
                for route in created_routes
            ]
        }

    # =========================================================
    # 10. GENERATE DAILY ROUTES FOR ALL EMPLOYEES
    # =========================================================

    async def generate_all_daily_routes(
        self,
        planDate: date
    ) -> dict[str, Any]:
        start_datetime = datetime.combine(planDate, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(TrackingHistory.personTracked)
            .where(
                TrackingHistory.dtTracked >= start_datetime,
                TrackingHistory.dtTracked < end_datetime,
            )
            .distinct()
        )

        result = await self.db.execute(stmt)
        person_ids = result.scalars().all()

        results = []

        for person_id in person_ids:
            try:
                person_result = await self.generate_daily_routes(
                    personTracked=person_id,
                    planDate=planDate
                )
                await self.db.commit()
                results.append(person_result)

            except Exception as exc:
                await self.db.rollback()
                results.append({
                    "status": "error",
                    "personTracked": person_id,
                    "planDate": str(planDate),
                    "message": str(exc)
                })

        return {
            "status": "completed",
            "planDate": str(planDate),
            "employeeCount": len(person_ids),
            "successCount": sum(
                1 for item in results
                if item["status"] == "success"
            ),
            "results": results
        }

    # =========================================================
    # 11. CURRENT ROUTE SEGMENT (CONTINUOUS + OFFLINE + JUMP)
    # =========================================================

    async def _build_current_route_payload(
        self,
        routePlanId: int | None,
        personTracked: int,
        points: list[TrackingHistory],
        route_status: str,
        now: datetime,
    ) -> dict[str, Any] | None:
        if not points or len(points) < 2:
            return None

        (
            coordinates,
            osrm_distance_m,
            osrm_duration_sec,
            method
        ) = await self.generate_segment_geometry(
            points,
            category=route_status
        )

        if not coordinates:
            return None

        route_geom = self.create_linestring(coordinates)
        if route_geom is None:
            return None

        metrics = self.calculate_segment_metrics(
            points,
            osrm_distance_m,
            osrm_duration_sec
        )

        return {
            "routePlanId": routePlanId,
            "personTracked": personTracked,
            "routeStatus": route_status,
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

    async def save_current_route(
        self,
        routePlanId: int | None,
        personTracked: int,
        points: list[TrackingHistory]
    ) -> tuple[CurrentRoute, str, list[CurrentRoute]] | None:
        if not points or len(points) < 2:
            return None

        now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)
        plan_date = points[0].dtTracked.date()
        start_datetime = datetime.combine(plan_date, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        # -----------------------------------------------------
        # 1. Single full-day CONTINUOUS route via OSRM
        # -----------------------------------------------------
        continuous_status = TrackingRouteStatus.CONTINUOUS.value
        continuous_data = await self._build_current_route_payload(
            routePlanId=routePlanId,
            personTracked=personTracked,
            points=points,
            route_status=continuous_status,
            now=now,
        )

        if continuous_data is None:
            return None

        existing_stmt = select(CurrentRoute).where(
            CurrentRoute.personTracked == personTracked,
            CurrentRoute.startTime >= start_datetime,
            CurrentRoute.startTime < end_datetime,
            CurrentRoute.routeStatus == continuous_status,
        )
        existing_result = await self.db.execute(existing_stmt)
        existing_continuous = existing_result.scalars().first()

        if existing_continuous:
            for key, value in continuous_data.items():
                setattr(existing_continuous, key, value)
            continuous_route = existing_continuous
            action = "updated"
        else:
            continuous_data["dtCreated"] = now
            continuous_route = CurrentRoute(**continuous_data)
            self.db.add(continuous_route)
            action = "created"

        # -----------------------------------------------------
        # 2. OFFLINE & JUMP routes via OSRM (with previous point)
        # -----------------------------------------------------
        delete_special_stmt = delete(CurrentRoute).where(
            CurrentRoute.personTracked == personTracked,
            CurrentRoute.startTime >= start_datetime,
            CurrentRoute.startTime < end_datetime,
            CurrentRoute.routeStatus.in_([
                TrackingRouteStatus.OFFLINE.value,
                TrackingRouteStatus.JUMP.value,
            ]),
        )
        await self.db.execute(delete_special_stmt)

        special_segments = self.extract_offline_and_jump_segments(points)
        special_routes: list[CurrentRoute] = []

        for segment in special_segments:
            seg_category = segment["category"]
            seg_points = segment["points"]

            seg_data = await self._build_current_route_payload(
                routePlanId=routePlanId,
                personTracked=personTracked,
                points=seg_points,
                route_status=seg_category,
                now=now,
            )

            if seg_data is None:
                continue

            seg_data["dtCreated"] = now
            seg_route = CurrentRoute(**seg_data)
            self.db.add(seg_route)
            special_routes.append(seg_route)

        await self.db.flush()
        return continuous_route, action, special_routes

    async def generate_current_routes(
        self,
        personTracked: int,
        planDate: date
    ) -> dict[str, Any]:
        points = await self.tracking_repo.get_histories_by_daily_route(
            personTracked,
            planDate
        )

        if not points or len(points) < 2:
            return {
                "status": "skipped",
                "reason": "Insufficient tracking points",
                "personTracked": personTracked,
                "trackingPointCount": len(points) if points else 0
            }

        await self.update_history_distances(points)

        routePlanId = await self.plan_stop_repo.get_route_plan_id(
            personTracked,
            planDate
        )

        result = await self.save_current_route(
            routePlanId=routePlanId,
            personTracked=personTracked,
            points=points
        )

        if result is None:
            return {
                "status": "skipped",
                "reason": "Unable to generate route geometry",
                "personTracked": personTracked
            }

        continuous_route, action, special_routes = result

        offline_count = sum(
            1 for r in special_routes
            if r.routeStatus == TrackingRouteStatus.OFFLINE.value
        )
        jump_count = sum(
            1 for r in special_routes
            if r.routeStatus == TrackingRouteStatus.JUMP.value
        )

        all_routes = [continuous_route, *special_routes]

        return {
            "status": "success",
            "action": action,
            "personTracked": personTracked,
            "routeId": continuous_route.routeId,
            "routePlanId": continuous_route.routePlanId,
            "routeStatus": continuous_route.routeStatus,
            "startTime": continuous_route.startTime,
            "endTime": continuous_route.endTime,
            "distance_m": continuous_route.distance_m,
            "expected_moving_time_sec": continuous_route.expected_moving_time_sec,
            "trackingPointCount": continuous_route.trackingPointCount,
            "offlineSegmentCount": offline_count,
            "jumpSegmentCount": jump_count,
            "segments": [
                {
                    "routeId": r.routeId,
                    "routeStatus": r.routeStatus,
                    "startTime": str(r.startTime),
                    "endTime": str(r.endTime),
                    "startTrackingId": r.startTrackingId,
                    "endTrackingId": r.endTrackingId,
                    "distance_m": r.distance_m,
                    "expected_moving_time_sec": r.expected_moving_time_sec,
                    "trackingPointCount": r.trackingPointCount,
                }
                for r in all_routes
            ],
        }

    async def generate_all_current_routes(
        self,
        planDate: date
    ) -> dict[str, Any]:
        start_datetime = datetime.combine(planDate, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        stmt = (
            select(TrackingHistory.personTracked)
            .where(
                TrackingHistory.dtTracked >= start_datetime,
                TrackingHistory.dtTracked < end_datetime,
            )
            .distinct()
        )

        result = await self.db.execute(stmt)
        person_ids = result.scalars().all()

        results = []

        for person_id in person_ids:
            try:
                person_result = await self.generate_current_routes(
                    personTracked=person_id,
                    planDate=planDate,
                )
                await self.db.commit()
                results.append(person_result)

            except Exception as exc:
                await self.db.rollback()
                results.append({
                    "status": "error",
                    "personTracked": person_id,
                    "planDate": str(planDate),
                    "message": str(exc),
                })

        success_count = sum(
            1 for item in results
            if item.get("status") == "success"
        )
        error_count = len(results) - success_count

        return {
            "status": "completed",
            "planDate": str(planDate),
            "employeeCount": len(person_ids),
            "successCount": success_count,
            "errorCount": error_count,
            "results": results,
        }

       
    
    async def get_current_route_summary(
        self,
        personTracked: int,
        planDate: date,
        routePlanId: int | None = None,
    ) -> CurrentRouteSummaryResponse | None:

        if isinstance(planDate, str):
            planDate = date.fromisoformat(planDate)

        start_datetime = datetime.combine(planDate, time.min)
        end_datetime = start_datetime + timedelta(days=1)

        # 1. Retrieve all routes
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
            )
            .order_by(
                CurrentRoute.startTime.asc(),
                CurrentRoute.routeId.asc(),
            )
        )

        if routePlanId is not None:
            stmt = stmt.where(
                CurrentRoute.routePlanId == routePlanId
            )

        result = await self.db.execute(stmt)
        rows = result.all()

        if not rows:
            return None

        # 2. Group routes by status
        route_groups = {
            "continuous": [],
            "offline": [],
            "jump": [],
        }

        for route_obj, route_geojson in rows:

            raw_status = route_obj.routeStatus

            if hasattr(raw_status, "value"):
                raw_status = raw_status.value

            status = str(raw_status or "").strip().lower()

            if status not in route_groups:
                print(
                    f"Unknown route status: {status}, "
                    f"Route ID: {route_obj.routeId}"
                )
                continue

            geom_dict = (
                json.loads(route_geojson)
                if route_geojson
                else None
            )

            item = CurrentRouteItem(
                routeId=route_obj.routeId,
                routeIds=[route_obj.routeId],
                routeCount=1,

                routePlanId=route_obj.routePlanId,
                personTracked=route_obj.personTracked,
                routeStatus=status,

                startTime=route_obj.startTime,
                endTime=route_obj.endTime,

                startTrackingId=route_obj.startTrackingId,
                endTrackingId=route_obj.endTrackingId,

                distance_m=route_obj.distance_m or 0,
                actual_moving_time_sec=(
                    route_obj.actual_moving_time_sec or 0
                ),
                expected_moving_time_sec=(
                    route_obj.expected_moving_time_sec or 0
                ),

                average_speed_kmh=route_obj.average_speed_kmh,
                trackingPointCount=(
                    route_obj.trackingPointCount or 0
                ),

                dtCreated=route_obj.dtCreated,
                updatedAt=route_obj.updatedAt,

                route_geom=geom_dict,
            )

            route_groups[status].append(item)

        # 3. Aggregate each status
        continuous_route = aggregate_route_group(
            route_groups["continuous"],
            "continuous",
        )

        offline_summary = aggregate_route_group(
            route_groups["offline"],
            "offline",
        )

        jump_summary = aggregate_route_group(
            route_groups["jump"],
            "jump",
        )

        # Keep existing response structure:
        # One aggregated object inside each list.
        offline_routes = (
            [offline_summary] if offline_summary else []
        )

        jump_routes = (
            [jump_summary] if jump_summary else []
        )

        # 4. Calculate daily summary
        all_summaries = [
            r for r in [
                continuous_route,
                offline_summary,
                jump_summary,
            ]
            if r is not None
        ]

        total_distance_m = sum(
            r.distance_m for r in all_summaries
        )

        offline_distance_m = (
            offline_summary.distance_m
            if offline_summary else 0.0
        )

        jump_distance_m = (
            jump_summary.distance_m
            if jump_summary else 0.0
        )

        actual_moving_time_sec = sum(
            r.actual_moving_time_sec for r in all_summaries
        )

        expected_moving_time_sec = sum(
            r.expected_moving_time_sec for r in all_summaries
        )

        tracking_point_count = sum(
            r.trackingPointCount for r in all_summaries
        )

        average_speed_kmh = (
            round(
                total_distance_m / actual_moving_time_sec * 3.6,
                2,
            )
            if actual_moving_time_sec > 0
            else None
        )

        start_time = min(
            (r.startTime for r in all_summaries if r.startTime),
            default=None,
        )

        end_time = max(
            (r.endTime for r in all_summaries if r.endTime),
            default=None,
        )

        resolved_plan_id = next(
            (
                r.routePlanId
                for r in all_summaries
                if r.routePlanId is not None
            ),
            routePlanId,
        )

        # 5. Return
        return CurrentRouteSummaryResponse(
            personTracked=personTracked,
            planDate=planDate,
            routePlanId=resolved_plan_id,

            startTime=start_time,
            endTime=end_time,

            total_distance_m=round(total_distance_m, 2),
            total_distance_km=round(
                total_distance_m / 1000, 3
            ),

            offline_distance_m=round(
                offline_distance_m, 2
            ),
            jump_distance_m=round(
                jump_distance_m, 2
            ),

            actual_moving_time_sec=round(
                actual_moving_time_sec, 2
            ),
            expected_moving_time_sec=round(
                expected_moving_time_sec, 2
            ),

            average_speed_kmh=average_speed_kmh,

            trackingPointCount=tracking_point_count,

            offlineSegmentCount=len(route_groups["offline"]),
            jumpSegmentCount=len(route_groups["jump"]),

            continuousRoute=continuous_route,
            offlineRoutes=offline_routes,
            jumpRoutes=jump_routes,
        )