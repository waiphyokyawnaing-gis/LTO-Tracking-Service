from datetime import date, datetime, time, timedelta
from typing import List
from zoneinfo import ZoneInfo

from sqlalchemy import select, and_, desc
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.tracking import TrackingCurrent, TrackingHistory
from app.schemas.tracking import (
    BatchLocationUpdateSchema,
    TrackingSummaryResponse,
)
from app.services.distance_service import DistanceService
from app.services.websocket_manager import ws_manager
from app.services.stop_detection.stop_detection_service import StopDetectionService
from app.services.tracking_service.tracking_status import calculate_tracking_metrics
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.repositories.tracking_repo.tracking_current_repository import TrackingCurrentRepository
from app.repositories.stop_repo.tracking_alert_repository import TrackingAlertRepository
from app.core.constants import TrackingMovementStatus
from app.utils.datetime import (
    to_utc,
    to_myanmar
)

class TrackingService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.history_repo = TrackingRepository(db)
        self.current_repo = TrackingCurrentRepository(db)
        self.alert_repo = TrackingAlertRepository(db)    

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

        for location in locations:
            if location.updated_at:
                location.updated_at = (
                    to_myanmar(
                        location.updated_at
                    )
                )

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
                TrackingCurrent.lto_id == lto_id
            )
        )
        current_location = result.scalar_one_or_none()

        if current_location and current_location.updated_at:
            current_location.updated_at = (
                to_myanmar(
                    current_location.updated_at
                )
            )

        return current_location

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

        # API input may be Myanmar time.
        # Normalize query boundaries to UTC.

        start_time_utc = (
            to_utc(
                start_time
            )
        )

        end_time_utc = (
            to_utc(
                end_time
            )
        )

        query = (
            select(TrackingHistory)
            .where(
                and_(
                    TrackingHistory.lto_id
                    == lto_id,

                    TrackingHistory.recorded_at
                    >= start_time_utc,

                    TrackingHistory.recorded_at
                    <= end_time_utc,
                )
            )
            .order_by(
                TrackingHistory.recorded_at.asc()
            )
        )

        result = await db.execute(query)

        location_history = result.scalars().all()

        for location in location_history:
            if location.recorded_at:
                location.recorded_at = (
                    to_myanmar(
                        location.recorded_at
                    )
                )
                location.movement_status = TrackingMovementStatus(location.movement_status).value

        return list(location_history)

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
        # Calculate distance/time
        # -----------------------------------------------------

        for i in range(1, len(points)):

            p1 = points[i - 1]
            p2 = points[i]

            dist = (
                DistanceService.haversine_meters(
                    p1.tracking_latitude,
                    p1.tracking_longitude,
                    p2.tracking_latitude,
                    p2.tracking_longitude,
                )
            )

            dt = (
                p2.recorded_at
                - p1.recorded_at
            ).total_seconds()

            if dt < 0:
                continue

            total_dist += dist

            speed = (
                p2.device_speed or 0.0
            )

            if speed > 2.0:
                moving_time += dt
            else:
                stopped_time += dt

        return TrackingSummaryResponse(

            lto_id=lto_id,

            total_distance_meters=round(
                total_dist,
                2,
            ),

            moving_time_seconds=round(
                moving_time,
                2,
            ),

            stopped_time_seconds=round(
                stopped_time,
                2,
            ),

            point_count=len(points),

            average_speed_kmh=(
                round(
                    sum(speeds)
                    / len(speeds),
                    2,
                )
                if speeds
                else 0.0
            ),

            max_speed_kmh=(
                max(speeds)
                if speeds
                else 0.0
            ),
        )
