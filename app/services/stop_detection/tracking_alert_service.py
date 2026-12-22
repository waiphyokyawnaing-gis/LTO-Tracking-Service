from datetime import datetime, date
from zoneinfo import ZoneInfo
from typing import Tuple, Optional, Any, Dict, List, Literal
from sqlalchemy.ext.asyncio import AsyncSession
import logging
from pyproj import Geod

from app.repositories.tracking_repo.tracking_current_repository import TrackingCurrentRepository
from app.repositories.stop_repo.tracking_alert_repository import TrackingAlertRepository
from app.schemas.suspicious_client import SuspiciousClientDetectRequest
from app.services.suspicious_clients_service.suspicious_client import SuspiciousClientDetectionService
from app.repositories.suspicious_clients.suspicious_repository import SuspiciousRepository
from app.route_engines.find_route_service import OSRMService
from app.core.constants import AlertType, AlertSeverity, AlertStatus
from app.utils.curve_line_geometry import create_curved_linestring
from app.schemas.tracking_alert import AlertResponse
from app.config import settings 


logger = logging.getLogger(__name__)


TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class TrackingAlertService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.current_repo = TrackingCurrentRepository(db)
        self.alert_repo = TrackingAlertRepository(db)
        self.suspi_service = SuspiciousClientDetectionService(db)
        self.suspi_repo = SuspiciousRepository(db)
        self.osrm_service = OSRMService()

    @staticmethod
    def calculate_alert_level(duration_sec: int) -> Optional[Tuple[str, str]]:
        minutes = duration_sec / 60.0
        if minutes >= 120:
            return AlertType.GPS_OFFLINE_120M.value, AlertSeverity.CRITICAL.value
        elif minutes >= 60:
            return AlertType.GPS_OFFLINE_60M.value, AlertSeverity.HIGH.value
        elif minutes >= 30:
            return AlertType.GPS_OFFLINE_30M.value, AlertSeverity.MEDIUM.value
        elif minutes >= 15:
            return AlertType.GPS_OFFLINE_15M.value, AlertSeverity.LOW.value
        return None

    async def check_offline_ltos(self):
        """
        Executed by 5-minute scheduler.

        Workflow:
            1. Check end-of-day cutoff.
            2. Retrieve current tracking records.
            3. Create or update OFFLINE alerts.
            4. Close recovered OFFLINE alerts.
            5. Run suspicious-client detection after recovery.
            6. Commit changes.

        Suspicious detection:
            PENDING -> DONE

        Failed detection remains PENDING for retry.
        """

        now_mmt = datetime.now(TIMEZONE).replace(tzinfo=None)

        # -------------------------------------------------
        # STEP 1: End-of-day cutoff
        # -------------------------------------------------

        if now_mmt.hour >= settings.WORK_END_HOUR:

            await self._auto_close_eod_alerts(now_mmt)

            return

        # -------------------------------------------------
        # STEP 2: Get current tracking records
        # -------------------------------------------------

        all_current = await self.current_repo.get_all_current()

        created_count = 0
        updated_count = 0
        closed_count = 0
        detection_count = 0

        for record in all_current:

            try:

                # -----------------------------------------
                # STEP 3: Calculate offline duration
                # -----------------------------------------

                if record.dtTracked is None:
                    continue

                offline_seconds = int(
                    (now_mmt - record.dtTracked).total_seconds()
                )

                # Protect against future timestamps.
                if offline_seconds < 0:
                    logger.warning(
                        "Future tracking timestamp. personTracked=%s",
                        record.personTracked,
                    )
                    continue

                level = self.calculate_alert_level(offline_seconds)

                open_alert = await self.alert_repo.get_open_alert(
                    record.personTracked
                )

                # =========================================
                # CASE A: STAFF IS OFFLINE
                # =========================================

                if level:

                    alert_type, severity = level
                    

                    if not open_alert:

                        await self.alert_repo.create_alert(
                            personTracked=record.personTracked,
                            eventType="OFFLINE",
                            status=AlertStatus.OPEN.value,
                            startTime=record.dtTracked,
                            duration_sec=offline_seconds,
                            lat=record.currentLatitude,
                            lon=record.currentLongitude,
                            alertType=alert_type,
                            suspiciousDetectionStatus="PENDING",
                            suspiciousDetectAt=now_mmt,
                        )

                        created_count += 1

                        logger.info(
                            "Offline alert created. personTracked=%s "
                            "duration=%s alertType=%s",
                            record.personTracked,
                            offline_seconds,
                            alert_type,
                        )

                    else:

                        await self.alert_repo.update_alert(
                            alert=open_alert,
                            alertType=alert_type,
                            duration_sec=offline_seconds,
                        )

                        updated_count += 1

                # =========================================
                # CASE B: STAFF TRACKING HAS RESUMED
                # =========================================

                elif open_alert:

                    close_time = record.dtTracked

                    logger.info(
                        "Offline alert recovered. "
                        "personTracked=%s alert_id=%s",
                        record.personTracked,
                        open_alert.id,
                    )

                    # -------------------------------------
                    # STEP 1: Close alert
                    # -------------------------------------

                    await self.alert_repo.close_alert(
                        alert=open_alert,
                        end_time=close_time,
                        status=AlertStatus.CLOSED.value,
                    )

                    # Explicitly ensure the detection is pending.
                    open_alert.suspiciousDetectionStatus = "PENDING"
                    open_alert.suspiciousDetectAt = now_mmt

                    await self.db.flush()

                    closed_count += 1

                    # -------------------------------------
                    # STEP 2: Run suspicious detection
                    # -------------------------------------

                    try:

                        async with self.db.begin_nested():

                            detection_result = (
                                await self._process_closed_offline_alert(
                                    alert=open_alert,
                                    end_lat=record.currentLatitude,
                                    end_lon=record.currentLongitude,
                                    close_time=close_time,
                                )
                            )

                        if detection_result:

                            detection_count += 1

                    except Exception:

                        logger.exception(
                            "Offline suspicious detection failed. "
                            "personTracked=%s alert_id=%s. "
                            "Detection remains pending.",
                            record.personTracked,
                            open_alert.id,
                        )

            except Exception:

                logger.exception(
                    "Offline tracking check failed. personTracked=%s",
                    record.personTracked,
                )

        # -------------------------------------------------
        # STEP 4: Commit transaction
        # -------------------------------------------------

        try:

            await self.db.commit()

        except Exception:

            await self.db.rollback()

            logger.exception(
                "Offline tracking scheduler transaction failed."
            )

            raise

        logger.info(
            "Offline tracking scheduler completed. "
            "total=%s created=%s updated=%s closed=%s "
            "detections=%s",
            len(all_current),
            created_count,
            updated_count,
            closed_count,
            detection_count,
        )
       
    
    async def _auto_close_eod_alerts(self, now_mmt: datetime):
        open_alerts = await self.alert_repo.get_all_open_alerts()

        for alert in open_alerts:
            duration_sec = int((now_mmt - alert.startTime).total_seconds())

            if duration_sec >= 120 * 60:
                await self.alert_repo.close_alert(
                    alert,
                    now_mmt,
                    status=AlertStatus.AUTO_CLOSED_EOD.value
                )

        await self.db.commit()



    async def _get_offline_point_curve_line(
        self,
        personTracked: int,
        target_date: date,
    ) -> List[Dict[str, Any]]:

        # -------------------------------------------------
        # STEP 1: Get closed offline alerts with coordinates
        # -------------------------------------------------

        alert_points = await self.alert_repo.get_all_closed_alerts_with_coordinates(
            personTracked=personTracked,
            target_date=target_date,
        )

        if not alert_points:
            logger.info(
                "No closed offline alerts found. personTracked=%s date=%s",
                personTracked,
                target_date,
            )
            return []

        # -------------------------------------------------
        # STEP 2: Generate curved geometries
        # -------------------------------------------------

        results = []

        for point in alert_points:

            alert = point["alert"]

            origin_lat = point["origin_lat"]
            origin_lon = point["origin_lon"]

            dest_lat = point["dest_lat"]
            dest_lon = point["dest_lon"]

            # ---------------------------------------------
            # Validate coordinates
            # ---------------------------------------------

            coordinates = [
                origin_lat,
                origin_lon,
                dest_lat,
                dest_lon,
            ]

            if any(value is None for value in coordinates):
                logger.warning(
                    "Missing tracking coordinates. alert_id=%s",
                    getattr(alert, "id", None),
                )
                continue

            try:

                # -----------------------------------------
                # Generate curved LineString
                # -----------------------------------------

                curve_geom = create_curved_linestring(
                    origin_lat=float(origin_lat),
                    origin_lon=float(origin_lon),
                    dest_lat=float(dest_lat),
                    dest_lon=float(dest_lon),
                    arc_ratio=0.15,
                    curve_points=30,
                    arc_direction=1,
                )

                # -----------------------------------------
                # Prepare output
                # -----------------------------------------
                results.append({
                    "alertData": AlertResponse.model_validate(alert).model_dump(mode="python"),

                    "origin_lat": float(origin_lat),
                    "origin_lon": float(origin_lon),

                    "dest_lat": float(dest_lat),
                    "dest_lon": float(dest_lon),

                    "curve_geom": curve_geom,
                })

            except (ValueError, TypeError, OverflowError) as exc:

                logger.warning(
                    "Failed to generate offline curve. alert_id=%s error=%s",
                    getattr(alert, "id", None),
                    exc,
                )

                continue

        # -------------------------------------------------
        # STEP 3: Return results
        # -------------------------------------------------

        logger.info(
            "Generated offline curved geometries. "
            "personTracked=%s date=%s total_alerts=%s generated=%s",
            personTracked,
            target_date,
            len(alert_points),
            len(results),
        )

        return results

    # Suspicious Client detection for Offline location


    # 1. Payload Preparation
    async def _run_suspicious_client_detection(
        self,
        person_id: int,
        visit_date: date,
        feature_id: int,
        feature_type: Literal["POINT", "LINESTRING"],
        coordinates: list[tuple[float, float]],
        delay_time_sec: float,
        source_label: str,
        travelMode: str,
    ) -> dict[str, Any] | None:

        # -------------------------------------------------
        # STEP 1: Validate detection parameters
        # -------------------------------------------------

        if delay_time_sec <= 0:
            return None

        if feature_type == "POINT" and len(coordinates) != 1:
            return None

        if feature_type == "LINESTRING" and len(coordinates) < 2:
            return None

        try:

            # -------------------------------------------------
            # STEP 2: Prepare detection request
            # -------------------------------------------------

            detect_request = SuspiciousClientDetectRequest(
                personId=person_id,
                visitDate=visit_date,
                feature_id=feature_id,
                feature_type=feature_type,
                coordinates=[
                    [float(lon), float(lat)]
                    for lon, lat in coordinates
                ],
                delay_time=float(delay_time_sec),
                travelMode=travelMode,
            )

            # -------------------------------------------------
            # STEP 3: Detect and save suspicious clients
            # -------------------------------------------------

            result = await self.suspi_service.detect_and_save(
                payload=detect_request,
                # auto_commit=False,
            )

            logger.info(
                "Suspicious detection completed. "
                "source=%s person=%s feature_id=%s "
                "feature_type=%s delay=%s",
                source_label,
                person_id,
                feature_id,
                feature_type,
                delay_time_sec,
            )

            return result

        except Exception:

            logger.exception(
                "Suspicious client detection failed. "
                "source=%s feature_id=%s personTracked=%s",
                source_label,
                feature_id,
                person_id,
            )

            raise


    async def _process_closed_offline_alert(
        self,
        alert: Any,
        end_lat: float,
        end_lon: float,
        close_time: datetime,
    ) -> dict[str, Any] | None:

        DISTANCE_THRESHOLD_M = 50.0
        geod = Geod(ellps="WGS84")

        # -------------------------------------------------
        # STEP 0: Check detection status
        # -------------------------------------------------

        if alert.suspiciousDetectionStatus == "DONE":
            logger.debug(
                "Offline suspicious detection already completed. alert_id=%s",
                alert.id,
            )
            return None

        # -------------------------------------------------
        # STEP 1: Get origin coordinates
        # -------------------------------------------------

        origin_lat = alert.latitude
        origin_lon = alert.longitude

        if any(v is None for v in (
            origin_lat, origin_lon, end_lat, end_lon
        )):
            logger.warning(
                "Missing offline coordinates. alert_id=%s",
                alert.id,
            )
            return None

        origin_lat = float(origin_lat)
        origin_lon = float(origin_lon)
        end_lat = float(end_lat)
        end_lon = float(end_lon)

        # -------------------------------------------------
        # STEP 2: Validate coordinates
        # -------------------------------------------------

        if not (
            -90 <= origin_lat <= 90
            and -90 <= end_lat <= 90
            and -180 <= origin_lon <= 180
            and -180 <= end_lon <= 180
        ):
            logger.warning(
                "Invalid offline coordinates. alert_id=%s",
                alert.id,
            )
            return None

        # -------------------------------------------------
        # STEP 3: Calculate geographical distance
        # -------------------------------------------------

        _, _, distance_m = geod.inv(
            origin_lon,
            origin_lat,
            end_lon,
            end_lat,
        )

        distance_m = abs(float(distance_m))

        # -------------------------------------------------
        # STEP 4: Calculate offline duration
        # -------------------------------------------------

        start_time = alert.startTime

        if start_time is None or close_time is None:
            logger.warning(
                "Missing offline timestamps. alert_id=%s",
                alert.id,
            )
            return None

        duration_sec = (
            close_time - start_time
        ).total_seconds()

        if duration_sec <= 0:
            logger.warning(
                "Invalid offline duration. alert_id=%s duration=%s",
                alert.id,
                duration_sec,
            )
            return None

        # -------------------------------------------------
        # STEP 5: Get staff travel mode
        # -------------------------------------------------

        travel_mode = await self.suspi_repo._get_staff_travel_mode(
            planBy=alert.personTracked,
            planDate=start_time.date(),
        )

        # -------------------------------------------------
        # STEP 6: Select detection geometry
        # -------------------------------------------------

        if distance_m > DISTANCE_THRESHOLD_M:

            # =============================================
            # LINESTRING: OSRM ROAD ROUTE
            # =============================================

            osrm_result = await self.osrm_service.simple_route(
                coordinates=[
                    (origin_lon, origin_lat),
                    (end_lon, end_lat),
                ]
            )

            if not osrm_result:
                logger.warning(
                    "OSRM route unavailable. alert_id=%s",
                    alert.id,
                )
                return None

            geometry = osrm_result.get("geometry") or {}

            if geometry.get("type") != "LineString":
                logger.warning(
                    "Invalid OSRM geometry. alert_id=%s",
                    alert.id,
                )
                return None

            route_coordinates = geometry.get("coordinates") or []

            if len(route_coordinates) < 2:
                logger.warning(
                    "Insufficient OSRM route coordinates. alert_id=%s",
                    alert.id,
                )
                return None

            coordinates = [
                (float(lon), float(lat))
                for lon, lat in route_coordinates
            ]

            feature_type = "LINESTRING"

        else:

            # =============================================
            # POINT: USE ORIGIN COORDINATE
            # =============================================

            coordinates = [
                (origin_lon, origin_lat)
            ]

            feature_type = "POINT"

        # -------------------------------------------------
        # STEP 7: Run suspicious-client detection
        # -------------------------------------------------

        result = await self._run_suspicious_client_detection(
            person_id=alert.personTracked,
            visit_date=start_time.date(),
            feature_id=alert.id,
            feature_type=feature_type,
            coordinates=coordinates,
            delay_time_sec=float(duration_sec),
            source_label="OFFLINE",
            travelMode=travel_mode,
        )

        # -------------------------------------------------
        # STEP 8: Confirm detection result
        # -------------------------------------------------

        if result is None:
            logger.warning(
                "Offline suspicious detection returned no result. "
                "alert_id=%s. Record remains eligible for retry.",
                alert.id,
            )
            return None

        # -------------------------------------------------
        # STEP 9: Update detection processing status
        # -------------------------------------------------

        alert.suspiciousDetectionStatus = "DONE"

        alert.suspiciousDetectAt = (
            datetime.now(TIMEZONE).replace(tzinfo=None)
        )

        await self.db.flush()

        # -------------------------------------------------
        # STEP 10: Log successful processing
        # -------------------------------------------------

        logger.info(
            "Offline suspicious detection completed. "
            "alert_id=%s personTracked=%s distance=%.2f "
            "duration=%s feature_type=%s status=DONE",
            alert.id,
            alert.personTracked,
            distance_m,
            int(duration_sec),
            feature_type,
        )

        return {
            "alert_id": alert.id,
            "distance_m": round(distance_m, 2),
            "duration_sec": int(duration_sec),
            "feature_type": feature_type,
            "suspiciousDetectionStatus": "DONE",
            "suspiciousDetectAt": alert.suspiciousDetectAt.isoformat(),
            "detection_result": result,
        }

    