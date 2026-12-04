from datetime import datetime, timedelta, time
from typing import List
from zoneinfo import ZoneInfo
import logging
from fastapi import HTTPException
from sqlalchemy import select, desc, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from app.models.tracking import TrackingCurrent, TrackingHistory
from app.schemas.tracking import BatchLocationUpdateSchema, TrackingSummaryResponse
from app.services.websocket_manager import ws_manager
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.services.distance_service import DistanceService
from app.route_engines.osrm_services import OSRMService
from app.services.tracking_service.tracking_status import calculate_tracking_metrics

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

        self.distance_service = DistanceService()

        self.osrm_service = OSRMService()

    # =========================================================
    # PROCESS BATCH LOCATION UPDATES
    # =========================================================

    @staticmethod
    async def process_location_updates(
        db: AsyncSession,
        data: BatchLocationUpdateSchema,
    ):

        if not data.points:
            return {
                "success": True,
                "message": "No tracking points received.",
                "recordsCreated": 0
            }

        try:

            # =================================================
            # 1. NORMALIZE ALL TIMESTAMPS TO MYANMAR TIME
            # =================================================

            normalized_points = []

            for p in data.points:

                myanmar_time = to_myanmar_naive(
                    p.dtTracked
                )

                normalized_points.append({
                    "point": p,
                    "dtTracked": myanmar_time
                })

            # Sort using Myanmar local time
            normalized_points.sort(
                key=lambda x: x["dtTracked"]
            )

            now = datetime.now(TIMEZONE).replace(
                tzinfo=None
            )

            # =================================================
            # 2. GET LATEST NORMAL TRACKING HISTORY
            #
            # Ignore PHOTO and SUBMIT records.
            # They must not affect normal GPS calculations.
            # =================================================

            stmt = (
                select(TrackingHistory)
                .where(
                    TrackingHistory.personTracked
                    == data.personTracked,

                    TrackingHistory.trackingPointType
                    == TrackingPointType.TRACKING.value
                )
                .order_by(
                    desc(TrackingHistory.dtTracked),
                    desc(TrackingHistory.trackingId)
                )
                .limit(1)
            )

            result = await db.execute(stmt)

            previous_record = result.scalar_one_or_none()

            previous_point = None

            if previous_record:

                previous_point = {

                    "trackingLatitude":
                        previous_record.trackingLatitude,

                    "trackingLongitude":
                        previous_record.trackingLongitude,

                    "dtTracked":
                        previous_record.dtTracked
                }

            # =================================================
            # 3. INITIALIZE HISTORY VARIABLES
            # =================================================

            history_records = []

            latest_point = None
            latest_timestamp = None
            latest_metrics = None

            latest_movement_status = None
            latest_movement_confidence = None

            # Check first point for each Myanmar calendar day
            first_point_checked_days = set()

            # =================================================
            # 4. PROCESS EACH TRACKING POINT
            # =================================================
            # for item in normalized_points:
            #     p = item["point"]
            #     dt_tracked = item["dtTracked"]

            rejected_accuracy_count = 0

            for item in normalized_points:

                p = item["point"]
                dt_tracked = item["dtTracked"]

                # ---------------------------------------------
                # Reject inaccurate GPS points
                # ---------------------------------------------
                try:
                    tracking_accuracy = (
                        float(p.trackingAccuracy)
                        if p.trackingAccuracy is not None
                        else None
                    )
                except (TypeError, ValueError):
                    tracking_accuracy = None

                if (
                    tracking_accuracy is not None
                    and tracking_accuracy > settings.GPS_MAX_ACCURACY_M
                ):
                    rejected_accuracy_count += 1

                    logger.warning(
                        "Skipping inaccurate GPS point. "
                        "personTracked=%s, accuracy=%s, dtTracked=%s",
                        data.personTracked,
                        tracking_accuracy,
                        dt_tracked,
                    )

                    continue

                # ---------------------------------------------
                # Current GPS point
                # ---------------------------------------------

                current_point = {

                    "trackingLatitude":
                        p.trackingLatitude,

                    "trackingLongitude":
                        p.trackingLongitude,

                    "dtTracked":
                        dt_tracked,

                    "trackingAccuracy":
                        p.trackingAccuracy,
                }

                # ---------------------------------------------
                # Calculate distance, duration and speed
                # ---------------------------------------------

                metrics = calculate_tracking_metrics(
                    previous_point,
                    current_point
                )

                # ---------------------------------------------
                # Myanmar calendar date
                # ---------------------------------------------

                tracking_date = dt_tracked.date()

                # ---------------------------------------------
                # Check first point of Myanmar day
                # ---------------------------------------------

                is_first_point_of_day = False

                if tracking_date not in first_point_checked_days:

                    first_point_checked_days.add(
                        tracking_date
                    )

                    # Myanmar day starts at 00:00:00
                    day_start = datetime.combine(
                        tracking_date,
                        time.min
                    )

                    # Myanmar day ends at next midnight
                    day_end = (
                        day_start + timedelta(days=1)
                    )

                    # -----------------------------------------
                    # Check existing normal tracking points
                    # for this Myanmar calendar day
                    # -----------------------------------------

                    day_stmt = (
                        select(TrackingHistory.trackingId)
                        .where(

                            TrackingHistory.personTracked
                            == data.personTracked,

                            TrackingHistory.trackingPointType
                            == TrackingPointType.TRACKING.value,

                            TrackingHistory.dtTracked
                            >= day_start,

                            TrackingHistory.dtTracked
                            < day_end
                        )
                        .limit(1)
                    )

                    day_result = await db.execute(
                        day_stmt
                    )

                    existing_day_point = (
                        day_result.scalar_one_or_none()
                    )

                    if existing_day_point is None:

                        is_first_point_of_day = True

                # ---------------------------------------------
                # Determine movement status
                # ---------------------------------------------

                if is_first_point_of_day:

                    movement_status = (
                        TrackingMovementStatus.START.value
                    )

                else:

                    movement_status = (
                        metrics["movement_status"]
                    )

                movement_confidence = (
                    metrics["movement_confidence"]
                )

                # ---------------------------------------------
                # Build TrackingHistory record
                # ---------------------------------------------

                history_record = TrackingHistory(

                    personTracked=data.personTracked,

                    trackingLatitude=p.trackingLatitude,

                    trackingLongitude=p.trackingLongitude,

                    trackingAccuracy=p.trackingAccuracy,

                    trackingSpeed=p.device_speed,

                    trackingHeading=p.trackingHeading,

                    batteryPercentage=p.batteryPercentage,

                    duration_sec=metrics["duration_sec"],

                    distance_m=metrics["distance_m"],

                    calculated_speed_kmh=(
                        metrics["calculated_speed_kmh"]
                    ),

                    movement_status=movement_status,

                    movement_confidence=movement_confidence,

                    trackingPointType=(
                        TrackingPointType.TRACKING.value
                    ),

                    # Myanmar local time, without timezone
                    dtTracked=dt_tracked,

                    dtUpdated=now
                )

                history_records.append(history_record)

                # ---------------------------------------------
                # Update previous point for next calculation
                # ---------------------------------------------

                previous_point = current_point

                latest_point = p

                latest_timestamp = dt_tracked

                latest_metrics = metrics

                latest_movement_status = movement_status

                latest_movement_confidence = (
                    movement_confidence
                )

            # =================================================
            # 5. SAVE TRACKING HISTORY
            # =================================================

            db.add_all(history_records)

            # =================================================
            # 6. UPDATE TRACKING CURRENT
            # =================================================

            if latest_point is not None:

                # TrackingCurrent.trackingAccuracy is NOT NULL.
                if latest_point.trackingAccuracy is None:

                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "trackingAccuracy is required "
                            "to update TrackingCurrent."
                        )
                    )

                # Model trackingHeading uses Integer
                trackingHeading = (
                    round(latest_point.trackingHeading)
                    if latest_point.trackingHeading is not None
                    else None
                )

                stmt = insert(
                    TrackingCurrent
                ).values(

                    personTracked=data.personTracked,

                    currentLatitude=(
                        latest_point.trackingLatitude
                    ),

                    currentLongitude=(
                        latest_point.trackingLongitude
                    ),

                    trackingAccuracy=(
                        latest_point.trackingAccuracy
                    ),

                    trackingHeading=trackingHeading,

                    batteryPercentage=(
                        latest_point.batteryPercentage
                    ),

                    trackingSpeed=(
                        latest_point.device_speed
                    ),

                    # Myanmar local time
                    dtTracked=latest_timestamp,

                    dtUpdated=now
                )

                update_stmt = (
                    stmt.on_conflict_do_update(

                        index_elements=[
                            TrackingCurrent.personTracked
                        ],

                        set_={

                            "currentLatitude":
                                stmt.excluded.currentLatitude,

                            "currentLongitude":
                                stmt.excluded.currentLongitude,

                            "trackingAccuracy":
                                stmt.excluded.trackingAccuracy,

                            "trackingHeading":
                                stmt.excluded.trackingHeading,

                            "batteryPercentage":
                                stmt.excluded.batteryPercentage,

                            "trackingSpeed":
                                stmt.excluded.trackingSpeed,

                            "dtTracked":
                                stmt.excluded.dtTracked,

                            "dtUpdated":
                                stmt.excluded.dtUpdated
                        },

                        # Do not replace current position
                        # with an older tracking point.
                        where=(
                            stmt.excluded.dtTracked
                            >= TrackingCurrent.dtTracked
                        )
                    )
                )

                await db.execute(update_stmt)

            # =================================================
            # 7. COMMIT DATABASE TRANSACTION
            # =================================================

            await db.commit()

            # =================================================
            # 8. WEBSOCKET UPDATE
            # =================================================

            latest_myanmar = latest_timestamp

            try:

                await ws_manager.publish_location_update(

                    data.personTracked,

                    {

                        "trackingLatitude":
                            latest_point.trackingLatitude,

                        "trackingLongitude":
                            latest_point.trackingLongitude,

                        "trackingAccuracy":
                            latest_point.trackingAccuracy,

                        "dtTracked": (
                            latest_myanmar.isoformat()
                            if latest_myanmar
                            else None
                        ),

                        "movement_status":
                            latest_movement_status,

                        "movement_confidence":
                            latest_movement_confidence,

                        "duration_sec":
                            latest_metrics["duration_sec"],

                        "distance_m":
                            latest_metrics["distance_m"],

                        "calculated_speed_kmh":
                            latest_metrics["calculated_speed_kmh"]
                    }
                )

            except Exception:

                # WebSocket failure must not invalidate
                # successfully committed tracking records.
                logger.exception(
                    "WebSocket update failed for personTracked=%s",
                    data.personTracked
                )

            # =================================================
            # 9. RETURN RESULT
            # =================================================

            return {

                "success": True,

                "message": (
                    "Tracking locations processed successfully."
                ),

                "personTracked": data.personTracked,

                "recordsCreated": len(history_records),

                "latestTimestamp": (
                    latest_timestamp.isoformat()
                    if latest_timestamp
                    else None
                )
            }

        except HTTPException:

            await db.rollback()
            raise

        except SQLAlchemyError:

            await db.rollback()

            logger.exception(
                "Database error processing tracking updates"
            )

            raise HTTPException(
                status_code=500,
                detail="Database error while processing tracking updates."
            )

        except Exception:

            await db.rollback()

            logger.exception(
                "Unexpected error processing tracking updates"
            )

            raise HTTPException(
                status_code=500,
                detail="Unexpected error while processing tracking updates."
            )

    


    def __init__(self, db: AsyncSession):
        self.db = db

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
