import asyncio
from datetime import date, datetime, time, timedelta
from inspect import isawaitable
import logging
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.core.constants import StopStatus, TrackingMovementStatus
from app.models.field_visit import FieldVisit
from app.models.stops import LitDelayOfflineTracking
from app.repositories.stop_repo.stop_repository import StopRepository
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.route_engines.osrm_services import OSRMService
from app.schemas.suspicious_client import SuspiciousClientDetectRequest
from app.services.distance_service import DistanceService
from app.services.suspicious_clients_service.suspicious_client import (
    SuspiciousClientDetectionService,
)
from app.utils.datetime import to_myanmar_naive, get_myanmar_day_range

logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use the timezone from settings


class StopDetectionService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.history_repo = TrackingRepository(db)
        self.stop_repo = StopRepository(db)
        self.distance_service = DistanceService()
        self.osrm_service = OSRMService()
        self.suspicious_service = SuspiciousClientDetectionService(db)

    @staticmethod
    def _get_person_id(point) -> int:
        return getattr(point, "personTracked", None) or getattr(point, "personTracked")

    async def _build_stop_result(
        self,
        personTracked: int,
        anchor,
        points: list,
    ) -> dict | None:
        """
        Build a stop result without writing to the database.
        """
        if anchor is None or not points:
            return None

        end_point = points[-1]

        start_time = anchor.dtTracked
        end_time = end_point.dtTracked

        duration_sec = int((end_time - start_time).total_seconds())
        threshold_sec = settings.STOP_MIN_THRESHOLD_MINUTES * 60

        if duration_sec < threshold_sec:
            return None

        # =============================================================
        # VALIDATE
        # =============================================================
        is_stationary = await self._validate_stationary_sequence(
            anchor=anchor,
            points=points,
        )

        if not is_stationary:
            return None

        # =============================================================
        # AVERAGE STOP LOCATION
        # =============================================================
        avg_lat = sum(p.trackingLatitude for p in points) / len(points)
        avg_lon = sum(p.trackingLongitude for p in points) / len(points)

        return {
            "personTracked": personTracked,
            "startTime": start_time,
            "endTime": end_time,
            "duration_sec": duration_sec,
            "duration_min": round(duration_sec / 60, 2),
            "startTrackingId": anchor.trackingId,
            "endTrackingId": end_point.trackingId,
            "first_str_tracking_id": points[0].trackingId,
            "latitude": avg_lat,
            "longitude": avg_lon,
            "point_count": len(points),
        }

    async def _validate_stationary_sequence(
        self,
        anchor,
        points: list,
    ) -> bool:
        for point in points:
            distance = self.distance_service.haversine_meters(
                anchor.trackingLatitude,
                anchor.trackingLongitude,
                point.trackingLatitude,
                point.trackingLongitude,
            )

            duration_sec = int((point.dtTracked - anchor.dtTracked).total_seconds())
            speed_kmh = 0.0

            if duration_sec > 0:
                speed_kmh = (distance / 1000.0) / (duration_sec / 3600.0)

            if (
                distance > settings.STOP_MAX_DRIFT_METERS
                or speed_kmh > settings.STOP_MAX_SPEED_KMH
            ):
                return False

        return True

    async def _get_road_distance(
        self,
        start_lat: float,
        start_lon: float,
        end_lat: float,
        end_lon: float,
    ) -> float | None:
        """
        Get road distance in meters using OSRM.
        """
        try:
            coords = [(start_lon, start_lat), (end_lon, end_lat)]

            if hasattr(self.osrm_service, "get_route"):
                result = self.osrm_service.get_route(coords[0], coords[1])
                if isawaitable(result):
                    result = await result
            else:
                result = await asyncio.to_thread(
                    self.osrm_service.find_route,
                    coords,
                )
                if isawaitable(result):
                    result = await result

            if not result:
                return None

            distance = result.get("distance")
            if distance is None:
                return None

            return float(distance)

        except Exception as exc:
            logger.warning("OSRM distance calculation failed: %s", exc)
            return None

    # =================================================================
    # MAIN STOP DETECTION ENTRY POINT
    # =================================================================
    async def detect_active_stops(self):
        """
        Main stop detection entry point:
        1. Get latest tracking points.
        2. Process existing open stops.
        3. Detect new stops when no open stop exists.
        4. Enrich closed stops using photo/submission events.
        5. Detect and score suspicious clients around closed stops.
        """
        latest_points = await self.history_repo.get_today_histories()

        logger.info(
            "Stop detection started. LTO count=%s",
            len(latest_points),
        )

        for latest_point in latest_points:
            personTracked = self._get_person_id(latest_point)

            try:
                open_stop = await self.stop_repo.get_open_stop(personTracked)

                if open_stop:
                    await self._process_open_stop(
                        open_stop=open_stop,
                        latest_point=latest_point,
                    )
                else:
                    await self._detect_stops_for_day(
                        latest_point=latest_point,
                    )

                # Enrich CLOSED stops with photo/submission info
                await self._enrich_closed_stops(
                    personTracked=personTracked,
                    reference_time=latest_point.dtTracked,
                )

                # Detect & upsert suspicious clients for today's CLOSED stops
                await self._detect_suspicious_clients_for_stops(
                    personTracked=personTracked,
                    reference_time=latest_point.dtTracked,
                )

            except Exception as exc:
                logger.exception(
                    "Stop detection failed for LTO=%s: %s",
                    personTracked,
                    exc,
                )

        await self.db.commit()
        logger.info("Stop detection completed")

    async def _process_open_stop(
        self,
        open_stop: LitDelayOfflineTracking,
        latest_point,
    ):
        """
        Continue or close an existing OPEN stop.
        """
        personTracked = self._get_person_id(latest_point)

        duration_sec = int(
            (latest_point.dtTracked - open_stop.startTime).total_seconds()
        )

        if duration_sec < 0:
            logger.warning(
                "Invalid stop duration. LTO=%s start=%s point=%s",
                personTracked,
                open_stop.startTime,
                latest_point.dtTracked,
            )
            return

        is_stationary = (
            latest_point.movement_status
            == TrackingMovementStatus.STATIONARY.value
        )

        # =============================================================
        # STR -> CONTINUE STOP
        # =============================================================
        if is_stationary:
            await self.stop_repo.update_stop(
                open_stop,
                latest_point.dtTracked,
                duration_sec,
                end_tracking_id=latest_point.trackingId,
            )

            logger.info(
                "STOP UPDATE [STR] LTO=%s startTrackingId=%s endTrackingId=%s duration=%ss",
                personTracked,
                open_stop.startTrackingId,
                latest_point.trackingId,
                duration_sec,
            )
            return

        # =============================================================
        # SMALL GPS DRIFT -> STILL STATIONARY
        # =============================================================
        straight_distance = self.distance_service.haversine_meters(
            open_stop.latitude,
            open_stop.longitude,
            latest_point.trackingLatitude,
            latest_point.trackingLongitude,
        )

        if straight_distance <= settings.STOP_MAX_DRIFT_METERS:
            await self.stop_repo.update_stop(
                open_stop,
                latest_point.dtTracked,
                duration_sec,
                end_tracking_id=latest_point.trackingId,
            )

            logger.info(
                "STOP UPDATE [GPS DRIFT] LTO=%s duration=%ss distance=%.2fm movement_status=%s",
                personTracked,
                duration_sec,
                straight_distance,
                latest_point.movement_status,
            )
            return

        # =============================================================
        # VALIDATE WITH OSRM OUTSIDE STOP RADIUS
        # =============================================================
        road_distance = await self._get_road_distance(
            open_stop.latitude,
            open_stop.longitude,
            latest_point.trackingLatitude,
            latest_point.trackingLongitude,
        )

        if road_distance is None:
            logger.warning(
                "OSRM unavailable. Keeping stop OPEN. LTO=%s",
                personTracked,
            )
            return

        speed_kmh = 0.0
        if duration_sec > 0:
            speed_kmh = (road_distance / 1000.0) / (duration_sec / 3600.0)

        if (
            road_distance <= settings.STOP_MAX_DRIFT_METERS
            and speed_kmh <= settings.STOP_MAX_SPEED_KMH
        ):
            await self.stop_repo.update_stop(
                open_stop,
                latest_point.dtTracked,
                duration_sec,
                end_tracking_id=latest_point.trackingId,
            )

            logger.info(
                "STOP UPDATE [OSRM] LTO=%s duration=%ss road_distance=%.2fm speed=%.2fkm/h",
                personTracked,
                duration_sec,
                road_distance,
                speed_kmh,
            )
            return

        # =============================================================
        # ACTUAL MOVEMENT CONFIRMED -> CLOSE STOP
        # =============================================================
        await self.stop_repo.close_stop(
            open_stop,
            latest_point.dtTracked,
            end_tracking_id=open_stop.endTrackingId,
        )

        logger.info(
            "STOP CLOSED LTO=%s duration=%ss road_distance=%.2fm speed=%.2fkm/h movement_status=%s",
            personTracked,
            duration_sec,
            road_distance,
            speed_kmh,
            latest_point.movement_status,
        )

    async def _detect_stops_for_day(
        self,
        latest_point,
    ):
        """
        Detect stops for the CURRENT Myanmar calendar day (naive Myanmar timestamps).
        """
        personTracked = self._get_person_id(latest_point)

        day_start, day_end = get_myanmar_day_range(
            latest_point.dtTracked
        )

        points = await self.history_repo.get_tracking_history(
            personTracked=personTracked,
            start_time=day_start,
            end_time=day_end,
        )

        if not points:
            return

        points = sorted(points, key=lambda p: p.dtTracked)

        logger.debug(
            "Current-day stop scan LTO=%s points=%s day_start=%s day_end=%s",
            personTracked,
            len(points),
            day_start,
            day_end,
        )

        previous_day_point = None
        first_point_is_str = (
            points[0].movement_status
            == TrackingMovementStatus.STATIONARY.value
        )

        if first_point_is_str:
            previous_day_point = (
                await self.history_repo.get_previous_tracking_history(
                    personTracked=personTracked,
                    before_time=day_start,
                )
            )

        stationary_sequence = []
        sequence_anchor = None

        for index, point in enumerate(points):
            is_stationary = (
                point.movement_status
                == TrackingMovementStatus.STATIONARY.value
            )

            if is_stationary:
                if not stationary_sequence:
                    if index > 0:
                        sequence_anchor = points[index - 1]
                    elif previous_day_point is not None:
                        sequence_anchor = previous_day_point
                    else:
                        sequence_anchor = None

                stationary_sequence.append(point)
                continue

            if stationary_sequence:
                if sequence_anchor is not None:
                    await self._evaluate_stationary_sequence(
                        personTracked=personTracked,
                        anchor=sequence_anchor,
                        points=stationary_sequence,
                    )
                else:
                    logger.debug(
                        "STR sequence skipped because anchor is unavailable LTO=%s first_str_tracking_id=%s",
                        personTracked,
                        stationary_sequence[0].trackingId,
                    )

                stationary_sequence = []
                sequence_anchor = None

        if stationary_sequence:
            if sequence_anchor is not None:
                await self._evaluate_stationary_sequence(
                    personTracked=personTracked,
                    anchor=sequence_anchor,
                    points=stationary_sequence,
                )
            else:
                logger.debug(
                    "Final STR sequence skipped because anchor is unavailable LTO=%s first_str_tracking_id=%s",
                    personTracked,
                    stationary_sequence[0].trackingId,
                )

    async def _evaluate_stationary_sequence(
        self,
        personTracked: int,
        anchor,
        points: list,
    ):
        """
        Evaluate one STR sequence and create/update a stop in tbl_LitDelayOfflineTracking.
        """
        if anchor is None or not points:
            return

        first_str = points[0]
        last_str = points[-1]

        start_tracking_id = anchor.trackingId
        end_tracking_id = last_str.trackingId

        start_time = anchor.dtTracked
        end_time = last_str.dtTracked

        elapsed_sec = int((end_time - start_time).total_seconds())
        threshold_sec = settings.STOP_MIN_THRESHOLD_MINUTES * 60

        if elapsed_sec < threshold_sec:
            logger.debug(
                "STOP REJECTED: duration below threshold LTO=%s duration=%.2f min threshold=%s min",
                personTracked,
                elapsed_sec / 60,
                settings.STOP_MIN_THRESHOLD_MINUTES,
            )
            return

        existing_stop = await self.stop_repo.get_stop_by_start_tracking_id(
            personTracked=personTracked,
            start_tracking_id=start_tracking_id,
        )

        if existing_stop:
            current_status = getattr(existing_stop, "status", None)
            if current_status in (StopStatus.OPEN, "OPEN"):
                await self.stop_repo.update_stop(
                    existing_stop,
                    end_time,
                    elapsed_sec,
                    end_tracking_id=end_tracking_id,
                )
            return

        is_stationary = await self._validate_stationary_sequence(
            anchor=anchor,
            points=points,
        )

        if not is_stationary:
            logger.warning(
                "STOP REJECTED: GPS movement detected LTO=%s anchor=%s end=%s",
                personTracked,
                start_tracking_id,
                end_tracking_id,
            )
            return

        avg_lat = sum(p.trackingLatitude for p in points) / len(points)
        avg_lon = sum(p.trackingLongitude for p in points) / len(points)

        await self.stop_repo.create_stop(
            personTracked=personTracked,
            lat=avg_lat,
            lon=avg_lon,
            startTime=start_time,
            endTime=end_time,
            duration_sec=elapsed_sec,
            startTrackingId=start_tracking_id,
            endTrackingId=end_tracking_id,
        )

        logger.info(
            "STOP CREATED LTO=%s startTrackingId=%s first_str=%s endTrackingId=%s duration=%.2f min lat=%.7f lon=%.7f",
            personTracked,
            start_tracking_id,
            first_str.trackingId,
            end_tracking_id,
            elapsed_sec / 60,
            avg_lat,
            avg_lon,
        )

    async def analyze_day_stops(
        self,
        personTracked: int,
        target_date: date | datetime,
    ) -> list[dict]:
        """
        Analyze one Myanmar calendar day for one LTO without writing to DB.
        """
        day_start, day_end = get_myanmar_day_range(target_date)

        points = await self.history_repo.get_tracking_history(
            personTracked=personTracked,
            start_time=day_start,
            end_time=day_end,
        )

        if not points:
            return []

        points = sorted(points, key=lambda p: p.dtTracked)

        previous_day_point = None
        if points[0].movement_status == TrackingMovementStatus.STATIONARY.value:
            previous_day_point = (
                await self.history_repo.get_previous_tracking_history(
                    personTracked=personTracked,
                    before_time=day_start,
                )
            )

        stationary_sequence = []
        sequence_anchor = None
        stops = []

        for index, point in enumerate(points):
            is_stationary = (
                point.movement_status
                == TrackingMovementStatus.STATIONARY.value
            )

            if is_stationary:
                if not stationary_sequence:
                    if index > 0:
                        sequence_anchor = points[index - 1]
                    elif previous_day_point is not None:
                        sequence_anchor = previous_day_point
                    else:
                        sequence_anchor = None

                stationary_sequence.append(point)
                continue

            if stationary_sequence:
                if sequence_anchor is not None:
                    stop = await self._build_stop_result(
                        personTracked=personTracked,
                        anchor=sequence_anchor,
                        points=stationary_sequence,
                    )
                    if stop is not None:
                        stops.append(stop)

                stationary_sequence = []
                sequence_anchor = None

        if stationary_sequence and sequence_anchor is not None:
            stop = await self._build_stop_result(
                personTracked=personTracked,
                anchor=sequence_anchor,
                points=stationary_sequence,
            )
            if stop is not None:
                stops.append(stop)

        logger.info(
            "Day stop analysis finished LTO=%s date=%s stops=%s",
            personTracked,
            target_date,
            len(stops),
        )
        return stops

    async def _enrich_closed_stops(
        self,
        personTracked: int,
        reference_time: datetime | None = None,
    ) -> None:
        """
        Classify CLOSED stops in tbl_LitDelayOfflineTracking using FieldVisit
        photo and submission events.
        """
        stmt = select(LitDelayOfflineTracking).where(
            LitDelayOfflineTracking.personTracked == personTracked,
            LitDelayOfflineTracking.eventType == "STOP",
            LitDelayOfflineTracking.status == "CLOSED",
            LitDelayOfflineTracking.endTime.is_not(None),
        )

        if reference_time is not None:
            day_start, day_end = get_myanmar_day_range(reference_time)
            stmt = stmt.where(
                LitDelayOfflineTracking.startTime >= day_start,
                LitDelayOfflineTracking.startTime < day_end,
            )

        result = await self.db.execute(stmt)
        closed_stops = result.scalars().all()

        if not closed_stops:
            return

        # Fetch all FieldVisit rows for this agent covering the closed stops' window
        min_start = min(s.startTime for s in closed_stops) - timedelta(hours=1)
        max_end = max(s.endTime for s in closed_stops) + timedelta(hours=1)

        fv_result = await self.db.execute(
            select(FieldVisit).where(
                FieldVisit.submitBy == personTracked,
                FieldVisit.createdAt >= min_start,
                FieldVisit.createdAt <= max_end,
            )
        )
        collections = fv_result.scalars().all()

        for stop in closed_stops:
            try:
                photo_found = False
                submit_found = False
                best_distance = float("inf")
                matched_case_id = None

                for collection in collections:
                    photo_ts = to_myanmar_naive(collection.photoTimestamp)
                    submit_ts = to_myanmar_naive(collection.submitTimestamp)

                    # ---------------------------------------------
                    # PHOTO EVENT
                    # ---------------------------------------------
                    if (
                        photo_ts is not None
                        and collection.photoLatitude is not None
                        and collection.photoLongitude is not None
                        and stop.latitude is not None
                        and stop.longitude is not None
                        and stop.startTime <= photo_ts <= stop.endTime
                    ):
                        photo_distance = self.distance_service.haversine_meters(
                            stop.latitude,
                            stop.longitude,
                            collection.photoLatitude,
                            collection.photoLongitude,
                        )

                        if photo_distance <= settings.STOP_MAX_DRIFT_METERS:
                            photo_found = True
                            if photo_distance < best_distance:
                                best_distance = photo_distance
                                matched_case_id = collection.caseId

                    # ---------------------------------------------
                    # SUBMISSION EVENT
                    # ---------------------------------------------
                    if (
                        submit_ts is not None
                        and collection.submitLatitude is not None
                        and collection.submitLongitude is not None
                        and stop.latitude is not None
                        and stop.longitude is not None
                        and stop.startTime <= submit_ts <= stop.endTime
                    ):
                        submit_distance = self.distance_service.haversine_meters(
                            stop.latitude,
                            stop.longitude,
                            collection.submitLatitude,
                            collection.submitLongitude,
                        )

                        if submit_distance <= settings.STOP_MAX_DRIFT_METERS:
                            submit_found = True
                            if submit_distance < best_distance:
                                best_distance = submit_distance
                                matched_case_id = collection.caseId

                # ---------------------------------------------
                # DETERMINE STOP TYPE & VISITED CLIENT
                # ---------------------------------------------
                if photo_found and submit_found:
                    stop.stopType = "Both"
                elif photo_found:
                    stop.stopType = "PHOTO_Capturing"
                elif submit_found:
                    stop.stopType = "Submitting"
                else:
                    stop.stopType = "None"

                stop.visitedClient = (
                    str(matched_case_id)
                    if matched_case_id is not None
                    else None
                )
                stop.updatedAt = datetime.now(TIMEZONE).replace(tzinfo=None)

                logger.info(
                    "Closed stop enriched: id=%s, personTracked=%s, stopType=%s, visitedClient=%s",
                    stop.id,
                    stop.personTracked,
                    stop.stopType,
                    stop.visitedClient,
                )

            except Exception:
                logger.exception(
                    "Failed to enrich stop id=%s for LTO=%s",
                    stop.id,
                    personTracked,
                )
                raise

    # =================================================================
    # SUSPICIOUS CLIENT DETECTION FOR CLOSED STOPS
    # =================================================================
    async def _detect_suspicious_clients_for_stops(
        self,
        personTracked: int,
        reference_time: datetime,
    ) -> None:
        """
        Run suspicious client detection for all CLOSED stops of the given LTO
        within the current Myanmar calendar day.
        """
        day_start, day_end = get_myanmar_day_range(reference_time)

        stmt = (
            select(LitDelayOfflineTracking)
            .where(
                LitDelayOfflineTracking.personTracked == personTracked,
                LitDelayOfflineTracking.eventType == "STOP",
                LitDelayOfflineTracking.status == "CLOSED",
                LitDelayOfflineTracking.endTime.is_not(None),
                LitDelayOfflineTracking.startTime >= day_start,
                LitDelayOfflineTracking.startTime < day_end,
                LitDelayOfflineTracking.latitude.is_not(None),
                LitDelayOfflineTracking.longitude.is_not(None),
                LitDelayOfflineTracking.duration_sec > 0,
            )
            .order_by(LitDelayOfflineTracking.startTime.asc())
        )

        result = await self.db.execute(stmt)
        closed_stops = result.scalars().all()

        for stop in closed_stops:
            try:
                visit_date = stop.startTime.date()

                payload = SuspiciousClientDetectRequest(
                    personId=stop.personTracked,
                    visitDate=visit_date,
                    feature_id=stop.id,
                    feature_type="POINT",
                    latitude=stop.latitude,
                    longitude=stop.longitude,
                    delay_time=float(stop.duration_sec),
                )

                detect_result = await self.suspicious_service.detect_and_save(
                    payload=payload,
                    auto_commit=False,
                )

                logger.info(
                    "Suspicious client scan for stop id=%s LTO=%s: "
                    "candidates=%s created=%s updated=%s",
                    stop.id,
                    personTracked,
                    detect_result["candidateCount"],
                    detect_result["createdCount"],
                    detect_result["updatedCount"],
                )

            except Exception:
                logger.exception(
                    "Failed suspicious client detection for stop id=%s LTO=%s",
                    stop.id,
                    personTracked,
                )