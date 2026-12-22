
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
from typing import Optional, Any
import logging
from app.models.tracking import TrackingHistory
from sqlalchemy import select
from app.route_engines.find_route_service import OSRMService
from app.schemas.suspicious_client import SuspiciousClientDetectRequest
from app.repositories.suspicious_clients.suspicious_repository import SuspiciousRepository
from app.services.suspicious_clients_service.suspicious_client import SuspiciousClientDetectionService
from app.core.constants import SusipciousCulprit


logger = logging.getLogger(__name__)

TRACKING_TYPE_MAPPING = {
    "submission": SusipciousCulprit.submission,
    "geotag": SusipciousCulprit.geotag,
}

class SuspiPayload:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.osrm_service = OSRMService()
        self.suspi_repo = SuspiciousRepository(db)
        self.suspicious_service = SuspiciousClientDetectionService(db)

    # ============================================================
    # 1. Get Previous and Next Location Data of Inuput Timestamp
    # ============================================================
    async def _get_previous_and_next_point(
        self,
        personTracked: int,
        timestamp: datetime,
    ) -> list[TrackingHistory]:

        previous_query = (
            select(TrackingHistory)
            .where(
                TrackingHistory.personTracked == personTracked,
                TrackingHistory.dtTracked < timestamp,
            )
            .order_by(TrackingHistory.dtTracked.desc())
            .limit(1)
        )

        next_query = (
            select(TrackingHistory)
            .where(
                TrackingHistory.personTracked == personTracked,
                TrackingHistory.dtTracked > timestamp,
            )
            .order_by(TrackingHistory.dtTracked.asc())
            .limit(1)
        )

        previous_result = await self.db.execute(previous_query)
        next_result = await self.db.execute(next_query)

        previous_point = previous_result.scalar_one_or_none()
        next_point = next_result.scalar_one_or_none()

        return [
            point
            for point in (previous_point, next_point)
            if point is not None
        ] 

    # ==================================================
    # 2. Estimate Delay Time
    # ==================================================
    
    async def delay_time(
        self,
        personTracked: int,
        origin_lat: float,
        origin_lon: float,
        timestamp: datetime,
    ) -> float:

        total_delay = 0.0

        try:
            # -------------------------------------------------
            # STEP 1: Validate input coordinates
            # -------------------------------------------------
            if not (-90 <= origin_lat <= 90):
                raise ValueError(f"Invalid latitude: {origin_lat}")

            if not (-180 <= origin_lon <= 180):
                raise ValueError(f"Invalid longitude: {origin_lon}")

            # -------------------------------------------------
            # STEP 2: Get previous and next tracking points
            # -------------------------------------------------
            points = await self._get_previous_and_next_point(
                personTracked=personTracked,
                timestamp=timestamp,
            )

            if not points:
                logger.warning(
                    "No tracking points found. personTracked=%s timestamp=%s",
                    personTracked,
                    timestamp,
                )
                return 0.0

            pre_point = None
            next_point = None

            for point in points:
                if point.dtTracked < timestamp:
                    pre_point = point

                elif point.dtTracked > timestamp:
                    next_point = point

            # -------------------------------------------------
            # STEP 3: Calculate previous point delay
            # -------------------------------------------------
            if pre_point is not None:

                pre_lat = pre_point.trackingLatitude
                pre_lon = pre_point.trackingLongitude

                if pre_lat is not None and pre_lon is not None:

                    pre_elapsed = (
                        timestamp - pre_point.dtTracked
                    ).total_seconds()

                    if pre_elapsed > 0:

                        coordinates = [
                            (pre_lon, pre_lat),
                            (origin_lon, origin_lat),
                        ]

                        try:
                            # Skip duplicate coordinates
                            if self._has_distinct_coordinates(coordinates):

                                pre_route = self.osrm_service.simple_route(
                                    coordinates=coordinates
                                )

                                if pre_route:
                                    pre_route_duration = float(
                                        pre_route.get("duration", 0.0)
                                    )

                                    if pre_route_duration >= 0:
                                        pre_delay = max(
                                            0.0,
                                            pre_elapsed - pre_route_duration,
                                        )

                                        total_delay += pre_delay

                            else:
                                logger.debug(
                                    "Previous route skipped: identical coordinates. "
                                    "personTracked=%s",
                                    personTracked,
                                )

                        except Exception:
                            logger.exception(
                                "Previous OSRM route failed. personTracked=%s",
                                personTracked,
                            )

            # -------------------------------------------------
            # STEP 4: Calculate next point delay
            # -------------------------------------------------
            if next_point is not None:

                next_lat = next_point.trackingLatitude
                next_lon = next_point.trackingLongitude

                if next_lat is not None and next_lon is not None:

                    next_elapsed = (
                        next_point.dtTracked - timestamp
                    ).total_seconds()

                    if next_elapsed > 0:

                        coordinates = [
                            (origin_lon, origin_lat),
                            (next_lon, next_lat),
                        ]

                        try:
                            # Skip duplicate coordinates
                            if self._has_distinct_coordinates(coordinates):

                                next_route = self.osrm_service.simple_route(
                                    coordinates=coordinates
                                )

                                if next_route:
                                    next_route_duration = float(
                                        next_route.get("duration", 0.0)
                                    )

                                    if next_route_duration >= 0:
                                        next_delay = max(
                                            0.0,
                                            next_elapsed - next_route_duration,
                                        )

                                        total_delay += next_delay

                            else:
                                logger.debug(
                                    "Next route skipped: identical coordinates. "
                                    "personTracked=%s",
                                    personTracked,
                                )

                        except Exception:
                            logger.exception(
                                "Next OSRM route failed. personTracked=%s",
                                personTracked,
                            )

            # -------------------------------------------------
            # STEP 5: Return total delay
            # -------------------------------------------------
            return round(total_delay, 2)

        except Exception:
            logger.exception(
                "Delay calculation failed. personTracked=%s timestamp=%s",
                personTracked,
                timestamp,
            )
            return 0.0


    @staticmethod
    def _has_distinct_coordinates(
        coordinates: list[tuple[float, float]],
    ) -> bool:

        if len(coordinates) < 2:
            return False

        first = coordinates[0]
        last = coordinates[-1]

        return (
            round(first[0], 7) != round(last[0], 7)
            or round(first[1], 7) != round(last[1], 7)
        )


    # ===============================================
    # 3. Build Payload
    # =============================================== 
    async def _run_collection_suspicious_detection(
        self,
        collection_record,
        tracking_records: list[TrackingHistory],
        now: datetime,
    ) -> dict[str, Any]:

        person_id = collection_record.submitBy

        created_count = 0
        updated_count = 0
        skipped_count = 0
        failed_count = 0

        results = []

        # -------------------------------------------------
        # STEP 1: Get staff travel mode
        # -------------------------------------------------
        travel_mode = await self.suspi_repo._get_staff_travel_mode(
            planBy=person_id,
            planDate=collection_record.submitTimestamp.date(),
        )

        # -------------------------------------------------
        # STEP 2: Process GEOTAG and SUBMISSION separately
        # -------------------------------------------------
        for tracking in tracking_records:

            try:

                # -----------------------------------------
                # Validate tracking coordinates
                # -----------------------------------------
                lat = tracking.trackingLatitude
                lon = tracking.trackingLongitude
                timestamp = tracking.dtTracked

                if lat is None or lon is None or timestamp is None:
                    skipped_count += 1
                    continue

                # -----------------------------------------
                # Calculate delay around this location
                # -----------------------------------------
                delay_seconds = await self.delay_time(
                    personTracked=person_id,
                    origin_lat=float(lat),
                    origin_lon=float(lon),
                    timestamp=timestamp,
                )

                if delay_seconds is None or delay_seconds <= 0:
                    skipped_count += 1

                    logger.info(
                        "Suspicious detection skipped: no positive delay. "
                        "person=%s tracking_id=%s type=%s",
                        person_id,
                        tracking.trackingId,
                        tracking.trackingPointType,
                    )
                    continue

                source_feature = TRACKING_TYPE_MAPPING.get(
                    tracking.trackingPointType.lower()
                )

                if source_feature is None:
                    raise ValueError(
                        f"Unsupported trackingPointType: {tracking.trackingPointType}"
                    )


                # -----------------------------------------
                # Build suspicious detection request
                # -----------------------------------------
                payload = SuspiciousClientDetectRequest(
                    personId=person_id,
                    visitDate=timestamp.date(),
                    feature_id=tracking.trackingId,
                    feature_type="POINT",
                    latitude=float(lat),
                    longitude=float(lon),
                    delay_time=float(delay_seconds),
                    sourceFeature=source_feature,
                    travelMode=travel_mode,
)

                # -----------------------------------------
                # Run suspicious detection
                # -----------------------------------------
                result = await self.suspicious_service.detect_and_save(
                    payload=payload,
                    auto_commit=False,
                )

                if result is None:
                    failed_count += 1
                    continue

                # -----------------------------------------
                # Collect result counters
                # -----------------------------------------
                created_count += result.get("createdCount", 0)
                updated_count += result.get("updatedCount", 0)

                results.append({
                    "trackingId": tracking.trackingId,
                    "trackingPointType": tracking.trackingPointType,
                    "timestamp": timestamp,
                    "delaySeconds": round(delay_seconds, 2),
                    "detectionResult": result,
                })

            except Exception:

                failed_count += 1

                logger.exception(
                    "Collection suspicious detection failed. "
                    "person=%s tracking_id=%s",
                    person_id,
                    getattr(tracking, "trackingId", None),
                )

        # -------------------------------------------------
        # STEP 3: Return summary
        # -------------------------------------------------
        return {
            "personTracked": person_id,
            "createdCount": created_count,
            "updatedCount": updated_count,
            "skippedCount": skipped_count,
            "failedCount": failed_count,
            "results": results,
        }
