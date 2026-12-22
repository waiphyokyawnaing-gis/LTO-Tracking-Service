from datetime import datetime
import httpx
from typing import List
from zoneinfo import ZoneInfo
import logging
from fastapi import HTTPException
from sqlalchemy import select, desc, and_, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from app.models.tracking import TrackingCurrent, TrackingHistory
from app.schemas.tracking import BatchLocationUpdateSchema, TrackingSummaryResponse
# from app.services.websocket_manager import ws_manager
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.services.distance_service import DistanceService
from app.route_engines.osrm_services import OSRMService
from app.services.tracking_service.tracking_status import calculate_tracking_metrics
from app.repositories.suspicious_clients.suspicious_repository import SuspiciousRepository
from app.utils.datetime import get_myanmar_day_range
from app.services.tracking_route.constant import JUMP_STATUSES

from app.core.constants import (
    TrackingPointType,
    TrackingMovementStatus
)
from app.config import settings
from app.utils.datetime import to_myanmar_naive


logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class TrackingService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.history_repo = TrackingRepository(db)
        self.suspi_repo = SuspiciousRepository(db)
        self.distance_service = DistanceService()
        self.osrm_service = OSRMService()

    async def _is_in_water_body(self, lat: float, lon: float) -> bool:
        """
        Check whether (lon, lat) falls inside any polygon in tbl_MyanmarWaterBody.
        Note: Change `geom` if your geometry column name is different (e.g. wkb_geometry).
        """
        stmt = text("""
            SELECT EXISTS (
                SELECT 1
                FROM "tbl_MyanmarWaterBody"
                WHERE ST_Within(
                    ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                    geom
                )
            )
        """)
        result = await self.db.execute(stmt, {"lon": lon, "lat": lat})
        return bool(result.scalar())


    async def _get_osrm_nearest_distance_m(self, lat: float, lon: float) -> float | None:
        """
        Query OSRM /nearest service and return distance in meters to the closest road/bridge.
        Returns None if request fails or no waypoint is found.
        """
        base_url = settings.OSRM_BASE_URL.rstrip("/")
        url = f"{base_url}/nearest/v1/driving/{lon},{lat}?number=1"

        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()

            waypoints = data.get("waypoints") or []
            if not waypoints:
                return None

            distance = waypoints[0].get("distance")
            return float(distance) if distance is not None else None
        except Exception as exc:
            logger.warning(
                "OSRM nearest check failed for lat=%s, lon=%s: %s",
                lat,
                lon,
                exc,
            )
            return None


    async def process_location_updates(
        self,
        data: BatchLocationUpdateSchema,
    ):
        if not data.points:
            return {
                "success": True,
                "message": "No tracking points provided.",
                "personTracked": data.personTracked,
                "recordsCreated": 0,
                "rejectedAccuracyCount": 0,
                "rejectedWaterBodyCount": 0,
                "latestTimestamp": None,
            }

        try:
            # =================================================
            # 1. FILTER ACCURACY, WATER BODY + OSRM NEAREST & NORMALIZE TIMESTAMPS
            # =================================================
            normalized_points = []
            rejected_accuracy_count = 0
            rejected_water_body_count = 0
            max_accuracy = 50

            for p in data.points:
                try:
                    tracking_accuracy = (
                        float(p.trackingAccuracy)
                        if p.trackingAccuracy is not None
                        else None
                    )
                except (TypeError, ValueError):
                    tracking_accuracy = None

                if tracking_accuracy is not None and tracking_accuracy > max_accuracy:
                    rejected_accuracy_count += 1
                    logger.warning(
                        "Skipping inaccurate GPS point. "
                        "personTracked=%s, accuracy=%s, dtTracked=%s",
                        data.personTracked,
                        tracking_accuracy,
                        p.dtTracked,
                    )
                    continue

                # Water body check -> if True, verify with OSRM nearest (<= 20m allowed)
                in_water = await self._is_in_water_body(
                    lat=float(p.trackingLatitude),
                    lon=float(p.trackingLongitude),
                )
                if in_water:
                    nearest_distance_m = await self._get_osrm_nearest_distance_m(
                        lat=float(p.trackingLatitude),
                        lon=float(p.trackingLongitude),
                    )
                    if (
                        nearest_distance_m is None
                        or nearest_distance_m > settings.WATER_BODY_MAX_ROAD_DISTANCE_M
                    ):
                        rejected_water_body_count += 1
                        logger.warning(
                            "Skipping GPS point in water body (far from road). "
                            "personTracked=%s, lat=%s, lon=%s, nearest_distance_m=%s, dtTracked=%s",
                            data.personTracked,
                            p.trackingLatitude,
                            p.trackingLongitude,
                            nearest_distance_m,
                            p.dtTracked,
                        )
                        continue

                normalized_points.append({
                    "point": p,
                    "dtTracked": to_myanmar_naive(p.dtTracked),
                })

            if not normalized_points:
                return {
                    "success": True,
                    "message": "No valid GPS points after accuracy and water body filtering.",
                    "personTracked": data.personTracked,
                    "recordsCreated": 0,
                    "rejectedAccuracyCount": rejected_accuracy_count,
                    "rejectedWaterBodyCount": rejected_water_body_count,
                    "latestTimestamp": None,
                }

            normalized_points.sort(key=lambda x: x["dtTracked"])

            now = datetime.now(TIMEZONE).replace(tzinfo=None)
            day_start, day_end = get_myanmar_day_range(normalized_points[0]["dtTracked"])

            # =================================================
            # 2. BATCH DB FETCH
            #    - Latest normal tracking point (1 query)
            # =================================================
            prev_stmt = (
                select(TrackingHistory)
                .where(
                    TrackingHistory.personTracked == data.personTracked,
                    TrackingHistory.dtTracked > day_start,
                    TrackingHistory.dtTracked < day_end,
                    TrackingHistory.movement_status.notin_(JUMP_STATUSES),
                )
                .order_by(
                    desc(TrackingHistory.dtTracked),
                    desc(TrackingHistory.trackingId),
                )
                .limit(1)
            )
            prev_result = await self.db.execute(prev_stmt)
            previous_record = prev_result.scalar_one_or_none()

            previous_point = None
            if previous_record:
                previous_point = {
                    "trackingLatitude": previous_record.trackingLatitude,
                    "trackingLongitude": previous_record.trackingLongitude,
                    "dtTracked": previous_record.dtTracked,
                }

            has_started_today = previous_record is not None

            # =================================================
            # 3. PROCESS & BUILD TRACKING HISTORY RECORDS
            # =================================================
            history_records = []
            latest_point = None
            latest_timestamp = None

            for item in normalized_points:
                p = item["point"]
                dt_tracked = item["dtTracked"]

                current_point = {
                    "trackingLatitude": p.trackingLatitude,
                    "trackingLongitude": p.trackingLongitude,
                    "dtTracked": dt_tracked,
                    "trackingAccuracy": p.trackingAccuracy,
                }

                metrics = calculate_tracking_metrics(previous_point, current_point)

                if not has_started_today:
                    movement_status = TrackingMovementStatus.START.value
                    has_started_today = True
                else:
                    movement_status = metrics["movement_status"]

                history_records.append(
                    TrackingHistory(
                        personTracked=data.personTracked,
                        trackingLatitude=p.trackingLatitude,
                        trackingLongitude=p.trackingLongitude,
                        trackingAccuracy=p.trackingAccuracy,
                        trackingSpeed=p.device_speed,
                        trackingHeading=p.trackingHeading,
                        batteryPercentage=p.batteryPercentage,
                        duration_sec=metrics["duration_sec"],
                        distance_m=metrics["distance_m"],
                        calculated_speed_kmh=metrics["calculated_speed_kmh"],
                        movement_status=movement_status,
                        movement_confidence=metrics["movement_confidence"],
                        trackingPointType=TrackingPointType.TRACKING.value,
                        dtTracked=dt_tracked,
                        dtUpdated=now,
                    )
                )

                previous_point = current_point
                latest_point = p
                latest_timestamp = dt_tracked

            # =================================================
            # 4. SAVE TRACKING HISTORY
            # =================================================
            self.db.add_all(history_records)

            # =================================================
            # 5. UPSERT TRACKING CURRENT
            # =================================================
            if latest_point is not None:
                if latest_point.trackingAccuracy is None:
                    raise HTTPException(
                        status_code=422,
                        detail="trackingAccuracy is required to update TrackingCurrent.",
                    )

                tracking_heading = (
                    round(latest_point.trackingHeading)
                    if latest_point.trackingHeading is not None
                    else None
                )

                insert_stmt = insert(TrackingCurrent).values(
                    personTracked=data.personTracked,
                    currentLatitude=latest_point.trackingLatitude,
                    currentLongitude=latest_point.trackingLongitude,
                    trackingAccuracy=latest_point.trackingAccuracy,
                    trackingHeading=tracking_heading,
                    batteryPercentage=latest_point.batteryPercentage,
                    trackingSpeed=latest_point.device_speed,
                    dtTracked=latest_timestamp,
                    dtUpdated=now,
                )

                upsert_stmt = insert_stmt.on_conflict_do_update(
                    index_elements=[TrackingCurrent.personTracked],
                    set_={
                        "currentLatitude": insert_stmt.excluded.currentLatitude,
                        "currentLongitude": insert_stmt.excluded.currentLongitude,
                        "trackingAccuracy": insert_stmt.excluded.trackingAccuracy,
                        "trackingHeading": insert_stmt.excluded.trackingHeading,
                        "batteryPercentage": insert_stmt.excluded.batteryPercentage,
                        "trackingSpeed": insert_stmt.excluded.trackingSpeed,
                        "dtTracked": insert_stmt.excluded.dtTracked,
                        "dtUpdated": insert_stmt.excluded.dtUpdated,
                    },
                    where=(insert_stmt.excluded.dtTracked >= TrackingCurrent.dtTracked),
                )

                await self.db.execute(upsert_stmt)

            # =================================================
            # 6. COMMIT & RETURN
            # =================================================
            await self.db.commit()

            return {
                "success": True,
                "message": "Tracking locations processed successfully.",
                "personTracked": data.personTracked,
                "recordsCreated": len(history_records),
                "rejectedAccuracyCount": rejected_accuracy_count,
                "rejectedWaterBodyCount": rejected_water_body_count,
                "latestTimestamp": (
                    latest_timestamp.isoformat() if latest_timestamp else None
                ),
            }

        except HTTPException:
            await self.db.rollback()
            raise

        except SQLAlchemyError:
            await self.db.rollback()
            logger.exception("Database error processing tracking updates")
            raise HTTPException(
                status_code=500,
                detail="Database error while processing tracking updates.",
            )

        except Exception:
            await self.db.rollback()
            logger.exception("Unexpected error processing tracking updates")
            raise HTTPException(
                status_code=500,
                detail="Unexpected error while processing tracking updates.",
            )
    # =========================================================
    # CURRENT LOCATIONS
    # =========================================================

    @staticmethod
    async def get_current_locations(
        db: AsyncSession,
    ) -> List[TrackingCurrent]:

        result = await db.execute(
            select(TrackingCurrent)
        )

        locations = list(result.scalars().all())

        # Database already stores Myanmar local time.
        # No timezone conversion is required.

        return locations

    # =========================================================
    # CURRENT LOCATION BY LTO
    # =========================================================

    @staticmethod
    async def get_current_by_id(
        db: AsyncSession,
        lto_id: int,
    ) -> TrackingCurrent | None:

        result = await db.execute(
            select(TrackingCurrent)
            .where(
                TrackingCurrent.personTracked == lto_id
            )
        )

        return result.scalar_one_or_none()

    # =========================================================
    # HISTORY
    # =========================================================

    @staticmethod
    async def get_history(
        db: AsyncSession,
        lto_id: int,
        start_time: datetime,
        end_time: datetime,
    ) -> List[TrackingHistory]:

        # Normalize API input to Myanmar local naive datetime.
        start_time = to_myanmar_naive(start_time)
        end_time = to_myanmar_naive(end_time)

        query = (
            select(TrackingHistory)
            .where(
                and_(
                    TrackingHistory.personTracked == lto_id,
                    TrackingHistory.dtTracked >= start_time,
                    TrackingHistory.dtTracked <= end_time,
                )
            )
            .order_by(
                TrackingHistory.dtTracked.asc()
            )
        )

        result = await db.execute(query)

        location_history = list(result.scalars().all())

        for location in location_history:

            if location.movement_status is not None:
                location.movement_status = (
                    TrackingMovementStatus(
                        location.movement_status
                    ).value
                )

        return location_history

    # =========================================================
    # SUMMARY
    # =========================================================

    @staticmethod
    async def get_summary(
        db: AsyncSession,
        lto_id: int,
        start_time: datetime,
        end_time: datetime,
    ) -> TrackingSummaryResponse:

        points = await TrackingService.get_history(
            db,
            lto_id,
            start_time,
            end_time,
        )

        if not points:
            return TrackingSummaryResponse(
                lto_id=lto_id,
                total_distance_meters=0,
                moving_time_seconds=0,
                stopped_time_seconds=0,
                point_count=0,
                average_speed_kmh=0,
                max_speed_kmh=0,
            )

        total_dist = 0.0
        moving_time = 0.0
        stopped_time = 0.0

        speeds = [
            p.device_speed
            for p in points
            if p.device_speed is not None
        ]

        # -----------------------------------------------------
        # Calculate distance and time
        # -----------------------------------------------------

        for i in range(1, len(points)):

            p1 = points[i - 1]
            p2 = points[i]

            dist = DistanceService.haversine_meters(
                p1.trackingLatitude,
                p1.trackingLongitude,
                p2.trackingLatitude,
                p2.trackingLongitude,
            )

            dt = (
                p2.dtTracked - p1.dtTracked
            ).total_seconds()

            if dt < 0:
                continue

            total_dist += dist

            speed = p2.device_speed or 0.0

            if speed > 2.0:
                moving_time += dt
            else:
                stopped_time += dt

        return TrackingSummaryResponse(
            lto_id=lto_id,
            total_distance_meters=round(total_dist, 2),
            moving_time_seconds=round(moving_time, 2),
            stopped_time_seconds=round(stopped_time, 2),
            point_count=len(points),
            average_speed_kmh=(
                round(sum(speeds) / len(speeds), 2)
                if speeds else 0.0
            ),
            max_speed_kmh=max(speeds) if speeds else 0.0,
        )
