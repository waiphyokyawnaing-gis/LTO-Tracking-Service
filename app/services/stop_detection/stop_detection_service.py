import logging
from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.tracking_repo.tracking_repository import TrackingRepository, select
from app.repositories.stop_repo.stop_repository import StopRepository
from app.models.stops import Stop
from app.models.field_visit import FieldVisit
from app.config import settings
from app.services.distance_service import DistanceService
from app.route_engines.osrm_services import OSRMService
from app.core.constants import TrackingMovementStatus, StopStatus


logger = logging.getLogger(__name__)


class StopDetectionService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.history_repo = TrackingRepository(db)
        self.stop_repo = StopRepository(db)
        self.distance_service = DistanceService()
        self.osrm_service = OSRMService()  # Initialize OSRMService

    async def _build_stop_result(
        self,
        lto_id: int,
        anchor,
        points: list,
    ) -> dict | None:
        """
        Build a stop result without writing to the database.
        """

        if anchor is None or not points:
            return None

        end_point = points[-1]

        start_time = anchor.recorded_at
        end_time = end_point.recorded_at

        duration_sec = int(
            (
                end_time - start_time
            ).total_seconds()
        )

        threshold_sec = (
            settings.STOP_MIN_THRESHOLD_MINUTES * 60
        )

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

        avg_lat = (
            sum(
                p.tracking_latitude
                for p in points
            )
            / len(points)
        )

        avg_lon = (
            sum(
                p.tracking_longitude
                for p in points
            )
            / len(points)
        )

        # =============================================================
        # RESULT
        # =============================================================

        return {
            "lto_id": lto_id,

            "start_time": start_time,
            "end_time": end_time,

            "duration_sec": duration_sec,
            "duration_min": round(
                duration_sec / 60,
                2,
            ),

            "start_tracking_id": anchor.tracking_id,
            "end_tracking_id": end_point.tracking_id,

            "first_str_tracking_id": points[0].tracking_id,

            "latitude": avg_lat,
            "longitude": avg_lon,

            "point_count": len(points),
        }

    async def _get_road_distance(
        self,
        start_lat: float,
        start_lon: float,
        end_lat: float,
        end_lon: float,
    ) -> float | None:
        """
        Get road distance in meters using OSRM.

        Returns:
            float: road distance in meters
            None: OSRM failed or returned invalid data
        """

        try:
            result = self.osrm_service.get_route(
                (start_lon, start_lat),
                (end_lon, end_lat),
            )

            if not result:
                return None

            distance = result.get("distance")

            if distance is None:
                return None

            return float(distance)

        except Exception as exc:
            logger.warning(
                "OSRM distance calculation failed: %s",
                exc,
            )

            return None

    # async def detect_active_stops(self):
    #     """
    #     Main stop detection entry point.

    #     For each LTO:

    #     1. Get latest tracking point.
    #     2. Check whether an OPEN stop exists.
    #     3. If OPEN:
    #         process the existing stop.
    #     4. If no OPEN:
    #         scan the current Myanmar day for new STR sequences.
    #     """

    #     latest_points = await self.history_repo.get_latest_histories()

    #     logger.info(
    #         "Stop detection started. LTO count=%s",
    #         len(latest_points),
    #     )

    #     for latest_point in latest_points:

    #         try:
    #             lto_id = latest_point.lto_id

    #             # =====================================================
    #             # CHECK OPEN STOP
    #             # =====================================================

    #             open_stop = await self.stop_repo.get_open_stop(
    #                 lto_id
    #             )

    #             # =====================================================
    #             # EXISTING STOP
    #             # =====================================================

    #             if open_stop:

    #                 await self._process_open_stop(
    #                     open_stop=open_stop,
    #                     latest_point=latest_point,
    #                 )

    #                 continue

    #             # =====================================================
    #             # NO OPEN STOP
    #             #
    #             # Search current Myanmar day for a new STR sequence.
    #             # =====================================================

    #             await self._detect_stops_for_day(
    #                 latest_point=latest_point,
    #             )

    #         except Exception as exc:

    #             logger.exception(
    #                 "Stop detection failed for LTO=%s: %s",
    #                 getattr(latest_point, "lto_id", None),
    #                 exc,
    #             )

    #     await self.db.commit()

    #     logger.info(
    #         "Stop detection completed"
    #     )

    async def detect_active_stops(self):
        """
        Main stop detection entry point.

        1. Get latest tracking points.
        2. Process existing open stops.
        3. Detect new stops when no open stop exists.
        4. Enrich closed stops using photo/submission events.
        """

        latest_points = await self.history_repo.get_today_histories()

        logger.info(
            "Stop detection started. LTO count=%s",
            len(latest_points),
        )

        for latest_point in latest_points:
            lto_id = latest_point.lto_id

            try:
                open_stop = await self.stop_repo.get_open_stop(lto_id)

                if open_stop:
                    await self._process_open_stop(
                        open_stop=open_stop,
                        latest_point=latest_point,
                    )
                else:
                    await self._detect_stops_for_day(
                        latest_point=latest_point,
                    )

                # Process CLS stops after stop detection has run.
                await self._enrich_closed_stops(lto_id)

            except Exception as exc:
                logger.exception(
                    "Stop detection failed for LTO=%s: %s",
                    lto_id,
                    exc,
                )

        await self.db.commit()

        logger.info("Stop detection completed")
        
    async def _process_open_stop(
        self,
        open_stop,
        latest_point,
    ):
        """
        Continue or close an existing OPEN stop.

        STR is the primary indication that the LTO is still stationary.

        If the latest point is not STR, we do NOT immediately close the
        stop. We validate the actual movement using Haversine and OSRM.
        """

        lto_id = latest_point.lto_id

        duration_sec = int(
            (
                latest_point.recorded_at
                - open_stop.start_time
            ).total_seconds()
        )

        if duration_sec < 0:

            logger.warning(
                "Invalid stop duration. "
                "LTO=%s start=%s point=%s",
                lto_id,
                open_stop.start_time,
                latest_point.recorded_at,
            )

            return

        # =============================================================
        # PRIMARY CHECK
        #
        # Is the latest tracking point stationary?
        # =============================================================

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
                latest_point.recorded_at,
                duration_sec,
                end_tracking_id=latest_point.tracking_id,
            )

            logger.info(
                "STOP UPDATE [STR] "
                "LTO=%s "
                "start_tracking_id=%s "
                "end_tracking_id=%s "
                "duration=%ss",
                lto_id,
                getattr(open_stop, "start_tracking_id", None),
                latest_point.tracking_id,
                duration_sec,
            )

            return

        # =============================================================
        # NOT STR
        #
        # Do not immediately close.
        #
        # GPS movement status can occasionally be wrong because of:
        # - GPS noise
        # - poor accuracy
        # - delayed points
        # - sudden calculated speed
        # =============================================================

        straight_distance = (
            self.distance_service.haversine_meters(
                open_stop.stop_latitude,
                open_stop.stop_longitude,
                latest_point.tracking_latitude,
                latest_point.tracking_longitude,
            )
        )

        # =============================================================
        # SMALL GPS DRIFT
        #
        # Still treat as stationary.
        # =============================================================

        if (
            straight_distance
            <= settings.STOP_MAX_DRIFT_METERS
        ):

            await self.stop_repo.update_stop(
                open_stop,
                latest_point.recorded_at,
                duration_sec,
                end_tracking_id=latest_point.tracking_id,
            )

            logger.info(
                "STOP UPDATE [GPS DRIFT] "
                "LTO=%s "
                "duration=%ss "
                "distance=%.2fm "
                "movement_status=%s",
                lto_id,
                duration_sec,
                straight_distance,
                latest_point.movement_status,
            )

            return

        # =============================================================
        # GPS MOVED OUTSIDE STOP RADIUS
        #
        # Validate with OSRM.
        # =============================================================

        road_distance = await self._get_road_distance(
            open_stop.stop_latitude,
            open_stop.stop_longitude,
            latest_point.tracking_latitude,
            latest_point.tracking_longitude,
        )

        # =============================================================
        # OSRM FAILURE
        #
        # Never close the stop just because routing failed.
        # =============================================================

        if road_distance is None:

            logger.warning(
                "OSRM unavailable. "
                "Keeping stop OPEN. "
                "LTO=%s",
                lto_id,
            )

            return

        # =============================================================
        # CALCULATE AVERAGE MOVEMENT SPEED
        # =============================================================

        speed_kmh = 0.0

        if duration_sec > 0:

            speed_kmh = (
                road_distance / 1000.0
            ) / (
                duration_sec / 3600.0
            )

        # =============================================================
        # STILL A STOP
        # =============================================================

        if (
            road_distance
            <= settings.STOP_MAX_DRIFT_METERS
            and speed_kmh
            <= settings.STOP_MAX_SPEED_KMH
        ):

            await self.stop_repo.update_stop(
                open_stop,
                latest_point.recorded_at,
                duration_sec,
                end_tracking_id=latest_point.tracking_id,
            )

            logger.info(
                "STOP UPDATE [OSRM] "
                "LTO=%s "
                "duration=%ss "
                "road_distance=%.2fm "
                "speed=%.2fkm/h",
                lto_id,
                duration_sec,
                road_distance,
                speed_kmh,
            )

            return

        # =============================================================
        # ACTUAL MOVEMENT CONFIRMED
        # =============================================================

        await self.stop_repo.close_stop(
            open_stop,
            latest_point.recorded_at,
            end_tracking_id=getattr(
                open_stop,
                "end_tracking_id",
                None,
            ),
        )

        logger.info(
            "STOP CLOSED "
            "LTO=%s "
            "duration=%ss "
            "road_distance=%.2fm "
            "speed=%.2fkm/h "
            "movement_status=%s",
            lto_id,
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
        Detect stops for the CURRENT Myanmar calendar day only.

        STR is derived from:

            previous_point -> current_point

        Therefore:

            previous point = stop anchor
            first STR      = first stationary indication
            last STR       = stop end

        Example:

            08:00 NORMAL
            08:05 STR
            08:10 STR
            08:15 STR
            08:20 STR
            08:25 NORMAL

        Stop:

            start_tracking_id = 08:00
            end_tracking_id   = 08:20
            start_time        = 08:00
            end_time          = 08:20

        Only the current Myanmar calendar day's tracking history
        is loaded, plus ONE point immediately before the day when
        required as the anchor.
        """

        lto_id = latest_point.lto_id

        # =============================================================
        # CURRENT MYANMAR DAY
        # =============================================================

        day_start_utc, day_end_utc = (
            self._get_myanmar_day_range_for_date(
                latest_point.recorded_at
            )
        )

        # =============================================================
        # LOAD CURRENT DAY ONLY
        # =============================================================

        points = await self.history_repo.get_tracking_history(
            lto_id=lto_id,
            start_time=day_start_utc,
            end_time=day_end_utc,
        )

        if not points:
            return

        # =============================================================
        # CHRONOLOGICAL ORDER
        # =============================================================

        points = sorted(
            points,
            key=lambda p: p.recorded_at,
        )

        logger.debug(
            "Current-day stop scan "
            "LTO=%s "
            "points=%s "
            "day_start=%s "
            "day_end=%s",
            lto_id,
            len(points),
            day_start_utc,
            day_end_utc,
        )

        # =============================================================
        # PREVIOUS POINT
        #
        # We only need this when the first point of the current day
        # belongs to an STR sequence.
        #
        # Do NOT load the previous day.
        # =============================================================

        previous_day_point = None

        first_point_is_str = (
            points[0].movement_status
            == TrackingMovementStatus.STATIONARY.value
        )

        if first_point_is_str:

            previous_day_point = (
                await self.history_repo.get_previous_tracking_history(
                    lto_id=lto_id,
                    before_time=day_start_utc,
                )
            )

        # =============================================================
        # STATE
        # =============================================================

        stationary_sequence = []

        # Point immediately before first STR
        sequence_anchor = None

        # =============================================================
        # SCAN CURRENT DAY
        # =============================================================

        for index, point in enumerate(points):

            is_stationary = (
                point.movement_status
                == TrackingMovementStatus.STATIONARY.value
            )

            # =========================================================
            # STR
            # =========================================================

            if is_stationary:

                # -----------------------------------------------------
                # FIRST STR OF THIS SEQUENCE
                # -----------------------------------------------------

                if not stationary_sequence:

                    if index > 0:
                        # Normal case:
                        # previous point exists inside current day.
                        sequence_anchor = points[index - 1]

                    elif previous_day_point is not None:
                        # STR sequence starts at midnight.
                        sequence_anchor = previous_day_point

                    else:
                        # We cannot determine the actual anchor.
                        sequence_anchor = None

                stationary_sequence.append(point)

                continue

            # =========================================================
            # NON-STR
            #
            # STR sequence has ended.
            # =========================================================

            if stationary_sequence:

                if sequence_anchor is not None:

                    await self._evaluate_stationary_sequence(
                        lto_id=lto_id,
                        anchor=sequence_anchor,
                        points=stationary_sequence,
                    )

                else:

                    logger.debug(
                        "STR sequence skipped because anchor "
                        "is unavailable "
                        "LTO=%s "
                        "first_str_tracking_id=%s",
                        lto_id,
                        stationary_sequence[0].tracking_id,
                    )

                stationary_sequence = []
                sequence_anchor = None

        # =============================================================
        # FINAL STR SEQUENCE
        #
        # LTO may still be stationary when scheduler runs.
        # =============================================================

        if stationary_sequence:

            if sequence_anchor is not None:

                await self._evaluate_stationary_sequence(
                    lto_id=lto_id,
                    anchor=sequence_anchor,
                    points=stationary_sequence,
                )

            else:

                logger.debug(
                    "Final STR sequence skipped because anchor "
                    "is unavailable "
                    "LTO=%s "
                    "first_str_tracking_id=%s",
                    lto_id,
                    stationary_sequence[0].tracking_id,
                )

    async def _evaluate_stationary_sequence(
        self,
        lto_id: int,
        anchor,
        points: list,
    ):
        """
        Evaluate one STR sequence.

        Anchor = point immediately before first STR.
        """

        if anchor is None:
            logger.warning(
                "STOP REJECTED: no anchor. LTO=%s",
                lto_id,
            )
            return

        if not points:
            logger.warning(
                "STOP REJECTED: no STR points. LTO=%s",
                lto_id,
            )
            return

        first_str = points[0]
        last_str = points[-1]

        start_tracking_id = anchor.tracking_id
        end_tracking_id = last_str.tracking_id

        start_time = anchor.recorded_at
        end_time = last_str.recorded_at

        # =============================================================
        # DURATION
        # =============================================================

        elapsed_sec = int(
            (
                end_time - start_time
            ).total_seconds()
        )

        threshold_sec = (
            settings.STOP_MIN_THRESHOLD_MINUTES * 60
        )

        logger.warning(
            "STOP CANDIDATE "
            "LTO=%s "
            "anchor=%s "
            "first_str=%s "
            "last_str=%s "
            "start=%s "
            "end=%s "
            "duration=%.2f min "
            "threshold=%s min",
            lto_id,
            start_tracking_id,
            first_str.tracking_id,
            end_tracking_id,
            start_time,
            end_time,
            elapsed_sec / 60,
            settings.STOP_MIN_THRESHOLD_MINUTES,
        )

        # =============================================================
        # THRESHOLD
        # =============================================================

        if elapsed_sec < threshold_sec:

            logger.warning(
                "STOP REJECTED: duration below threshold "
                "LTO=%s "
                "duration=%.2f min "
                "threshold=%s min",
                lto_id,
                elapsed_sec / 60,
                settings.STOP_MIN_THRESHOLD_MINUTES,
            )

            return

        # =============================================================
        # EXISTING STOP
        # =============================================================

        existing_stop = (
            await self.stop_repo.get_stop_by_start_tracking_id(
                lto_id=lto_id,
                start_tracking_id=start_tracking_id,
            )
        )

        if existing_stop:

            logger.warning(
                "STOP ALREADY EXISTS "
                "LTO=%s "
                "start_tracking_id=%s "
                "status=%s",
                lto_id,
                start_tracking_id,
                getattr(existing_stop, "status", None),
            )

            if (
                getattr(existing_stop, "status", None)
                == StopStatus.OPEN
            ):
                await self.stop_repo.update_stop(
                    existing_stop,
                    end_time,
                    elapsed_sec,
                    end_tracking_id=end_tracking_id,
                )

            return

        # =============================================================
        # VALIDATE GPS
        # =============================================================

        is_stationary = await self._validate_stationary_sequence(
            anchor=anchor,
            points=points,
        )

        if not is_stationary:

            logger.warning(
                "STOP REJECTED: GPS movement detected "
                "LTO=%s "
                "anchor=%s "
                "end=%s",
                lto_id,
                start_tracking_id,
                end_tracking_id,
            )

            return

        # =============================================================
        # AVERAGE LOCATION
        # =============================================================

        avg_lat = sum(
            p.tracking_latitude
            for p in points
        ) / len(points)

        avg_lon = sum(
            p.tracking_longitude
            for p in points
        ) / len(points)

        # =============================================================
        # CREATE STOP
        # =============================================================

        await self.stop_repo.create_stop(
            lto_id=lto_id,
            lat=avg_lat,
            lon=avg_lon,
            start_time=start_time,
            end_time=end_time,
            duration_sec=elapsed_sec,
            start_tracking_id=start_tracking_id,
            end_tracking_id=end_tracking_id,
        )

        logger.warning(
            "STOP CREATED "
            "LTO=%s "
            "start_tracking_id=%s "
            "first_str_tracking_id=%s "
            "end_tracking_id=%s "
            "duration=%.2f min "
            "lat=%.7f "
            "lon=%.7f",
            lto_id,
            start_tracking_id,
            first_str.tracking_id,
            end_tracking_id,
            elapsed_sec / 60,
            avg_lat,
            avg_lon,
        )

    async def _validate_stationary_sequence(
        self,
        anchor,
        points: list,
    ) -> bool:

        for point in points:

            distance = self.distance_service.haversine_meters(
                anchor.tracking_latitude,
                anchor.tracking_longitude,
                point.tracking_latitude,
                point.tracking_longitude,
            )

            # if distance <= settings.STOP_MAX_DRIFT_METERS:
            #     continue

            # # Only call OSRM if GPS drift exceeds 50 m
            # road_distance = await self._get_road_distance(
            #     anchor.tracking_latitude,
            #     anchor.tracking_longitude,
            #     point.tracking_latitude,
            #     point.tracking_longitude,
            # )

            # if road_distance is None:
            #     continue

            duration_sec = int(
                (
                    point.recorded_at
                    - anchor.recorded_at
                ).total_seconds()
            )

            speed_kmh = 0.0

            if duration_sec > 0:
                speed_kmh = (
                    distance / 1000.0
                ) / (
                    duration_sec / 3600.0
                )

            if (
                distance > settings.STOP_MAX_DRIFT_METERS
                or speed_kmh > settings.STOP_MAX_SPEED_KMH
            ):
                return False

        return True
    
    def _get_myanmar_day_range_for_date(
        self,
        date: date,
    ):
        MYANMAR_TZ = ZoneInfo("Asia/Yangon")
        UTC_TZ = timezone.utc
        
        """
        Return UTC boundaries for the Myanmar calendar day
        corresponding to the supplied UTC date.

        Example:

            input:
                2026-09-16

            Myanmar day:
                2026-09-16 00:00
                2026-09-17 00:00

            UTC range:
                2026-09-15 17:30 UTC
                2026-09-16 17:30 UTC
        """

        # ---------------------------------------------------------
        # Myanmar midnight
        # ---------------------------------------------------------

        myanmar_start = datetime.combine(
            date,
            time.min,
        ).replace(
            tzinfo=MYANMAR_TZ
        )

        # ---------------------------------------------------------
        # Next Myanmar midnight
        # ---------------------------------------------------------

        myanmar_end = (
            myanmar_start
            + timedelta(days=1)
        )

        # ---------------------------------------------------------
        # Convert Myanmar time → UTC
        # ---------------------------------------------------------

        utc_start = myanmar_start.astimezone(
            UTC_TZ
        )

        utc_end = myanmar_end.astimezone(
            UTC_TZ
        )

        return utc_start, utc_end

    async def analyze_day_stops(
        self,
        lto_id: int,
        date,
    ) -> list[dict]:
        """
        Analyze one Myanmar calendar day for one LTO.

        This uses the same STR-based stop detection logic as
        detect_active_stops().

        The point immediately before the first STR is used
        as the anchor.

        The previous day's data is NOT loaded. Only one point
        immediately before the requested Myanmar day is fetched
        when required.
        """

        # =============================================================
        # MYANMAR DAY RANGE
        # =============================================================

        day_start_utc, day_end_utc = (
            self._get_myanmar_day_range_for_date(date)
        )

        # =============================================================
        # LOAD CURRENT DAY ONLY
        # =============================================================

        points = await self.history_repo.get_tracking_history(
            lto_id=lto_id,
            start_time=day_start_utc,
            end_time=day_end_utc,
        )

        if not points:
            return []

        points = sorted(
            points,
            key=lambda p: p.recorded_at,
        )

        # =============================================================
        # PREVIOUS POINT
        # =============================================================

        previous_day_point = None

        if (
            points[0].movement_status
            == TrackingMovementStatus.STATIONARY.value
        ):

            previous_day_point = (
                await self.history_repo.get_previous_tracking_history(
                    lto_id=lto_id,
                    before_time=day_start_utc,
                )
            )

        # =============================================================
        # STATE
        # =============================================================

        stationary_sequence = []
        sequence_anchor = None

        stops = []

        # =============================================================
        # PROCESS POINTS
        # =============================================================

        for index, point in enumerate(points):

            is_stationary = (
                point.movement_status
                == TrackingMovementStatus.STATIONARY.value
            )

            # =========================================================
            # STR
            # =========================================================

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

            # =========================================================
            # NON-STR
            # =========================================================

            if stationary_sequence:

                if sequence_anchor is not None:

                    stop = await self._build_stop_result(
                        lto_id=lto_id,
                        anchor=sequence_anchor,
                        points=stationary_sequence,
                    )

                    if stop is not None:
                        stops.append(stop)

                stationary_sequence = []
                sequence_anchor = None

        # =============================================================
        # FINAL STR SEQUENCE
        # =============================================================

        if stationary_sequence:

            if sequence_anchor is not None:

                stop = await self._build_stop_result(
                    lto_id=lto_id,
                    anchor=sequence_anchor,
                    points=stationary_sequence,
                )

                if stop is not None:
                    stops.append(stop)

        logger.info(
            "Day stop analysis finished "
            "LTO=%s "
            "date=%s "
            "stops=%s",
            lto_id,
            date,
            len(stops),
        )

        return stops

    async def _enrich_closed_stops(self, lto_id: int) -> None:
        """
        Classify closed stops using photo and submission events.

        Rules:
        - Only process stops with status CLS.
        - Photo and submission timestamps must fall within
        the stop's start_time and end_time.
        - The respective GPS point must be within 50 meters.
        - Update stop_type and visited_client.
        """

        # Find closed stops for this LTO.
        # Reprocessing is safe because the result is recalculated.
        result = await self.db.execute(
            select(Stop).where(
                Stop.lto_id == lto_id,
                Stop.status == "CLS",
                Stop.end_time.is_not(None),
            )   
        )

        closed_stops = result.scalars().all()

        for stop in closed_stops:
            try:
                # Find collection records for the same LTO whose
                # photo or submission timestamps overlap this stop.
                result = await self.db.execute(
                    select(FieldVisit).where(
                        FieldVisit.lto_id == stop.lto_id,
                        (
                            (
                                FieldVisit.photo_timestamp
                                >= stop.start_time
                            )
                            & (
                                FieldVisit.photo_timestamp
                                <= stop.end_time
                            )
                        )
                        |
                        (
                            (
                                FieldVisit.submit_timestamp
                                >= stop.start_time
                            )
                            & (
                                FieldVisit.submit_timestamp
                                <= stop.end_time
                            )
                        ),
                    )
                )

                collections = result.scalars().all()

                photo_found = False
                submit_found = False

                # One stop can potentially contain multiple events.
                # Track the nearest valid event's contract.
                best_distance = float("inf")
                matched_contract_id = None

                for collection in collections:

                    # ---------------------------------------------
                    # PHOTO EVENT
                    # ---------------------------------------------

                    if (
                        collection.photo_timestamp is not None
                        and collection.photo_latitude is not None
                        and collection.photo_longitude is not None
                        and stop.start_time
                        <= collection.photo_timestamp
                        <= stop.end_time
                    ):
                        photo_distance = self.distance_service.haversine_meter(
                            stop.stop_latitude,
                            stop.stop_longitude,
                            collection.photo_latitude,
                            collection.photo_longitude,
                        )

                        if photo_distance <= settings.STOP_MAX_DRIFT_METERS:
                            photo_found = True

                            if photo_distance < best_distance:
                                best_distance = photo_distance
                                matched_contract_id = (
                                    collection.contract_id
                                )

                    # ---------------------------------------------
                    # SUBMISSION EVENT
                    # ---------------------------------------------

                    if (
                        collection.submit_timestamp is not None
                        and collection.submit_latitude is not None
                        and collection.submit_longitude is not None
                        and stop.start_time
                        <= collection.submit_timestamp
                        <= stop.end_time
                    ):
                        submit_distance = self.distance_service.haversine_meter(
                            stop.stop_latitude,
                            stop.stop_longitude,
                            collection.submit_latitude,
                            collection.submit_longitude,
                        )

                        if submit_distance <= settings.STOP_MAX_DRIFT_METERS:
                            submit_found = True

                            if submit_distance < best_distance:
                                best_distance = submit_distance
                                matched_contract_id = (
                                    collection.contract_id
                                )

                # ---------------------------------------------
                # DETERMINE STOP TYPE
                # ---------------------------------------------

                if photo_found and submit_found:
                    stop.stop_type = "Both"

                elif photo_found:
                    stop.stop_type = "PHOTO_Capturing"

                elif submit_found:
                    stop.stop_type = "Submitting"

                else:
                    stop.stop_type = "None"

                # ---------------------------------------------
                # UPDATE VISITED CLIENT
                # ---------------------------------------------

                stop.visited_client = (
                    str(matched_contract_id)
                    if matched_contract_id is not None
                    else None
                )

                stop.updated_at = datetime.now(timezone.utc)

                logger.info(
                    "Closed stop enriched: stop_id=%s, "
                    "lto_id=%s, stop_type=%s, visited_client=%s",
                    stop.stop_id,
                    stop.lto_id,
                    stop.stop_type,
                    stop.visited_client,
                )

            except Exception:
                logger.exception(
                    "Failed to enrich stop_id=%s for LTO=%s",
                    stop.stop_id,
                    lto_id,
                )
                raise