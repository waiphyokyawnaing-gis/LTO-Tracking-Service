import logging
import math
import httpx
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models.assign_contract import LtoAssignContract
from app.models.suspicious_clients import LTOSuspiciousClient
from app.repositories.suspicious_clients.suspicious_repository import (
    SuspiciousRepository,
)
from app.schemas.suspicious_client import (
    SuspiciousClientDetectRequest,
)
from app.services.suspicious_clients_service.osrm_service import (
    OsrmService,
)
from app.services.suspicious_clients_service.score_model import (
    SuspiciousScoreModel,
)
from app.utils.datetime import now_myanmar, get_myanmar_day_range

logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo(settings.TIMEZONE)

ALGORITHM_VERSION = "v1.0.0"


class SuspiciousClientDetectionService:

    def __init__(self, db: AsyncSession):

        self.db = db

        self.score_model = SuspiciousScoreModel()

        self.suspi_repo = SuspiciousRepository(db)

        self.osrm = OsrmService()

    # =========================================================
    # 1. FEATURE GEOMETRY
    # =========================================================

    @staticmethod
    def _normalize_feature_type(
        feature_type: Any,
    ) -> str:

        if hasattr(feature_type, "value"):
            feature_type = feature_type.value

        return str(feature_type).strip().upper()

    @staticmethod
    def _build_wkt_geometry(
        payload: SuspiciousClientDetectRequest,
    ) -> str:

        feature_type = (
            SuspiciousClientDetectionService
            ._normalize_feature_type(payload.feature_type)
        )

        if feature_type == "POINT":

            if payload.latitude is None or payload.longitude is None:
                raise ValueError(
                    "POINT requires latitude and longitude"
                )

            if not -90 <= payload.latitude <= 90:
                raise ValueError("Invalid latitude")

            if not -180 <= payload.longitude <= 180:
                raise ValueError("Invalid longitude")

            return (
                f"POINT("
                f"{float(payload.longitude)} "
                f"{float(payload.latitude)}"
                f")"
            )

        if feature_type == "LINESTRING":

            coordinates = payload.coordinates or []

            if len(coordinates) < 2:
                raise ValueError(
                    "LINESTRING requires at least two coordinates"
                )

            points = []

            for coord in coordinates:

                if len(coord) < 2:
                    raise ValueError(
                        "Invalid LINESTRING coordinate"
                    )

                lon = float(coord[0])
                lat = float(coord[1])

                if not -180 <= lon <= 180:
                    raise ValueError("Invalid longitude")

                if not -90 <= lat <= 90:
                    raise ValueError("Invalid latitude")

                points.append(f"{lon} {lat}")

            return (
                f"LINESTRING("
                f"{', '.join(points)}"
                f")"
            )

        raise ValueError(
            f"Unsupported feature type: {feature_type}"
        )

    # =========================================================
    # 2. TRAVEL MODE
    # =========================================================
    async def _resolve_staff_travel_mode(
        self,
        payload: SuspiciousClientDetectRequest,
    ) -> str:

        raw_mode = getattr(
            payload,
            "travelMode",
            None,
        )

        if raw_mode is None:

            raw_mode = await self.suspi_repo._get_staff_travel_mode(
                planBy=payload.personId,
                planDate=payload.visitDate,
            )

        if hasattr(raw_mode, "value"):
            raw_mode = raw_mode.value

        if not raw_mode:
            raw_mode = "FOT"

        return str(raw_mode).strip().upper()

    # =========================================================
    # 3. BUFFER CALCULATION
    # =========================================================
    @staticmethod
    def _calculate_buffer_radius(
        speed_mps: float,
        delay_time_sec: float,
    ) -> float:

        if speed_mps <= 0:
            raise ValueError(
                "Travel speed must be greater than zero"
            )

        if delay_time_sec < 0:
            raise ValueError(
                "Delay time cannot be negative"
            )

        raw_buffer = speed_mps * delay_time_sec

        return min(
            max(
                raw_buffer,
                settings.MIN_BUFFER_RADIUS_M,
            ),
            settings.MAX_BUFFER_RADIUS_M,
        )

    # =========================================================
    # 4. POINT BUFFER QUERY
    # =========================================================
    async def _query_contracts_in_point_buffer(
        self,
        person_id: int,
        longitude: float,
        latitude: float,
        buffer_radius_m: float,
    ) -> list[Any]:

        if buffer_radius_m <= 0:
            raise ValueError(
                "Buffer radius must be greater than zero"
            )

        ref_geom = func.ST_SetSRID(
            func.ST_MakePoint(
                longitude,
                latitude,
            ),
            4326,
        )

        client_point = func.ST_SetSRID(
            func.ST_MakePoint(
                LtoAssignContract.homeLongitude,
                LtoAssignContract.homeLatitude,
            ),
            4326,
        )

        distance_expr = func.ST_Distance(
            cast(client_point, Geography),
            cast(ref_geom, Geography),
        )

        stmt = (
            select(
                LtoAssignContract,
                distance_expr.label(
                    "nearest_distance_m"
                ),
                func.ST_X(ref_geom).label(
                    "nearest_lon"
                ),
                func.ST_Y(ref_geom).label(
                    "nearest_lat"
                ),
            )
            .where(
                LtoAssignContract.assignedTo == person_id,
                LtoAssignContract.caseId.is_not(None),
                LtoAssignContract.homeLatitude.is_not(None),
                LtoAssignContract.homeLongitude.is_not(None),

                func.ST_DWithin(
                    cast(client_point, Geography),
                    cast(ref_geom, Geography),
                    buffer_radius_m,
                ),

                LtoAssignContract.homeLatitude.between(
                    -90, 90
                ),

                LtoAssignContract.homeLongitude.between(
                    -180, 180
                ),
            )
            .order_by(distance_expr.asc())
        )

        result = await self.db.execute(stmt)

        return list(result.all())

    # =========================================================
    # 5. LINESTRING BUFFER QUERY
    # =========================================================
    async def _query_contracts_in_linestring_buffer(
        self,
        person_id: int,
        wkt_geom: str,
        buffer_radius_m: float,
    ) -> list[Any]:

        if buffer_radius_m <= 0:
            raise ValueError(
                "Buffer radius must be greater than zero"
            )

        ref_geom = func.ST_SetSRID(
            func.ST_GeomFromText(wkt_geom),
            4326,
        )

        client_point = func.ST_SetSRID(
            func.ST_MakePoint(
                LtoAssignContract.homeLongitude,
                LtoAssignContract.homeLatitude,
            ),
            4326,
        )

        # Actual distance in meters
        distance_expr = func.ST_Distance(
            cast(client_point, Geography),
            cast(ref_geom, Geography),
        )

        # Closest point on the route.
        # Geometry calculation is used for closest-point location.
        # Geography distance is used for accurate meter measurement.
        closest_point = func.ST_ClosestPoint(
            ref_geom,
            client_point,
        )

        nearest_lon = func.ST_X(
            closest_point
        )

        nearest_lat = func.ST_Y(
            closest_point
        )

        stmt = (
            select(
                LtoAssignContract,

                distance_expr.label(
                    "nearest_distance_m"
                ),

                nearest_lon.label(
                    "nearest_lon"
                ),

                nearest_lat.label(
                    "nearest_lat"
                ),
            )
            .where(
                LtoAssignContract.assignedTo == person_id,
                LtoAssignContract.caseId.is_not(None),
                LtoAssignContract.homeLatitude.is_not(None),
                LtoAssignContract.homeLongitude.is_not(None),

                LtoAssignContract.homeLatitude.between(
                    -90, 90
                ),

                LtoAssignContract.homeLongitude.between(
                    -180, 180
                ),

                func.ST_DWithin(
                    cast(client_point, Geography),
                    cast(ref_geom, Geography),
                    buffer_radius_m,
                ),
            )
            .order_by(distance_expr.asc())
        )

        result = await self.db.execute(stmt)

        return list(result.all())

    # =========================================================
    # 6. NORMALIZE AND DEDUPLICATE CANDIDATES
    # =========================================================

    @staticmethod
    def _deduplicate_candidates(
        buffer_rows: list[Any],
    ) -> dict[int, tuple]:

        contracts_by_case = {}

        for row in buffer_rows:

            contract = row[0]
            dist_m = row[1]
            nearest_lon = row[2]
            nearest_lat = row[3]

            if contract.caseId is None:
                continue

            if dist_m is None:
                continue

            distance = float(dist_m)

            if not math.isfinite(distance):
                continue

            if nearest_lon is None or nearest_lat is None:
                continue

            nearest_lon = float(nearest_lon)
            nearest_lat = float(nearest_lat)

            if not math.isfinite(nearest_lon) or not math.isfinite(nearest_lat):
                continue

            case_id = int(contract.caseId)

            candidate = (
                contract,
                distance,
                nearest_lon,
                nearest_lat,
            )

            existing = contracts_by_case.get(case_id)

            if (
                existing is None
                or distance < existing[1]
            ):
                contracts_by_case[case_id] = candidate

        return contracts_by_case

    # =========================================================
    # 7. LOAD PLANNED STOP EVIDENCE
    # =========================================================

    async def _load_planned_stop_evidence(
        self,
        person_id: int,
        visit_date: date,
    ) -> tuple[dict[int, int], dict[int, float]]:

        plan_stops = await self.suspi_repo.get_planned_stops(
            person_id=person_id,
            visit_date=visit_date,
        )

        planned_seq_by_case = {}
        required_time_by_case = {}

        for stop in plan_stops:

            try:

                case_id = int(stop.caseId)

                sequence = int(stop.sequenceNo)

                required_time = float(
                    stop.visitDuration_sec or 0
                )

                planned_seq_by_case[case_id] = sequence

                required_time_by_case[case_id] = required_time

            except (TypeError, ValueError):
                logger.warning(
                    "Invalid planned stop data: planStopId=%s",
                    getattr(stop, "planStopId", None),
                )

        return (
            planned_seq_by_case,
            required_time_by_case,
        )

    # =========================================================
    # 8. LOAD EXISTING SUSPICIOUS RECORDS
    # =========================================================

    async def _load_existing_records(
        self,
        person_id: int,
        visit_date: date,
        case_ids: list[int],
    ) -> dict[int, LTOSuspiciousClient]:

        if not case_ids:
            return {}

        raw_existing = (
            await self.suspi_repo.get_existing_suspicious_records(
                person_id=person_id,
                visit_date=visit_date,
                case_ids=case_ids,
            )
        )

        if raw_existing is None:
            return {}

        if isinstance(raw_existing, dict):

            return {
                int(case_id): record
                for case_id, record in raw_existing.items()
            }

        if isinstance(raw_existing, list):

            return {
                int(record.caseId): record
                for record in raw_existing
            }

        return {
            int(raw_existing.caseId): raw_existing
        }

    # =========================================================
    # 9. ROUTE SEQUENCE EVIDENCE
    # =========================================================

    @staticmethod
    def _calculate_route_sequence_evidence(
        submitted_case_ids: set[int],
        planned_seq_by_case: dict[int, int],
    ) -> tuple[int | None, int | None]:

        collected_sequences = [
            planned_seq_by_case[case_id]
            for case_id in submitted_case_ids
            if case_id in planned_seq_by_case
        ]

        if not collected_sequences:
            return None, None

        return (
            min(collected_sequences),
            max(collected_sequences),
        )
    # =========================================================
    # 10. BUILD SCORE AND REASON
    # =========================================================

    def _calculate_suspicion_scores(
        self,
        contract: LtoAssignContract,
        case_id: int,
        nearest_distance_m: float,
        osrm_duration_sec: float,
        delay_time_sec: float,
        visit_date: date,
        planned_seq_by_case: dict[int, int],
        required_time_by_case: dict[int, float],
        min_collected_seq: int | None,
        max_collected_seq: int | None,
        history_count_by_case: dict[int, int],
    ) -> dict[str, Any]:

        # Spatial evidence (40)
        osrm_time_score = (
            self.score_model._score_osrm_travel_time(
                osrm_duration_sec, delay_time_sec
            )
        )

        nearest_dist_score = (
            self.score_model._score_distance_from_feature(
                nearest_distance_m
            )
        )

        spatial_total = (
            osrm_time_score + nearest_dist_score
        )

        # Behavioral evidence (30)
        delay_score = (
            self.score_model._score_delay_duration(
                delay_time_sec
            )
        )

        was_planned = case_id in planned_seq_by_case

        planned_route_score = (
            8.0 if was_planned else 0.0
        )

        in_between_sequence = False

        if (
            was_planned
            and min_collected_seq is not None
            and max_collected_seq is not None
        ):

            client_seq = planned_seq_by_case[case_id]

            in_between_sequence = (
                min_collected_seq
                < client_seq
                < max_collected_seq
            )

        route_sequence_score = (
            12.0 if in_between_sequence else 0.0
        )

        behavioral_total = (
            delay_score
            + planned_route_score
            + route_sequence_score
        )

        # Business evidence (20)
        priority_score = (
            self.score_model._score_priority(
                contract.businessPriority
            )
        )

        payment_due_score, due_label = (
            self.score_model._score_payment_due(
                contract.dueDate,
                visit_date,
            )
        )

        past_visits = history_count_by_case.get(
            case_id,
            0,
        )

        visit_history_score, history_label = (
            self.score_model._score_visit_history(
                past_visits
            )
        )

        business_total = (
            priority_score
            + payment_due_score
            + visit_history_score
        )

        # Total
        total_score = round(
            spatial_total
            + behavioral_total
            + business_total,
            2,
        )

        suspicion_level = (
            self.score_model._classify_suspicion_level(
                total_score
            )
        )

        # Keep actual route proximity separate from planned status
        is_on_route = nearest_distance_m <= 100.0

        return {
            "total_score": total_score,
            "suspicion_level": suspicion_level,
            "is_on_route": is_on_route,
            "was_planned": was_planned,
            "nearest_dist_score": nearest_dist_score,
            "osrm_time_score": osrm_time_score,
            "payment_due_score": payment_due_score,
            "visit_history_score": visit_history_score,
            "priority_score": priority_score,
            "required_visit_time": required_time_by_case.get(
                case_id
            ),
            "reason": {
                "scores": {
                    "spatialTotal": spatial_total,
                    "osrmTravelTimeScore": osrm_time_score,
                    "nearestDistanceScore": nearest_dist_score,
                    "behavioralTotal": behavioral_total,
                    "delayDurationScore": delay_score,
                    "plannedRouteScore": planned_route_score,
                    "routeSequenceScore": route_sequence_score,
                    "inRouteSequence": in_between_sequence,
                    "businessTotal": business_total,
                    "priorityScore": priority_score,
                    "paymentDueScore": payment_due_score,
                    "paymentDueStatus": due_label,
                    "visitHistoryScore": visit_history_score,
                    "visitHistoryStatus": history_label,
                    "pastVisitCount": past_visits,
                },
            },
        }

    # =========================================================
    # 11. UPDATE EXISTING RECORD
    # =========================================================
    @staticmethod
    def _update_suspicious_record(
        record: LTOSuspiciousClient,
        contract: LtoAssignContract,
        payload: SuspiciousClientDetectRequest,
        nearest_distance_m: float,
        scores: dict[str, Any],
        reason: dict,
        now: datetime,
    ) -> str:
        """
        Update an existing suspicious-client record according to
        suspicion score and review status.

        Returns:
            SKIP:
                Score < 40, or new score is not higher than
                the existing unreviewed score.

            UPDATE:
                Existing record is unreviewed and new score is higher.

            INSERT_NEW:
                Existing record has already been reviewed.
                Caller must insert a new record.
        """

        MIN_SUSPICION_SCORE = 40.0

        new_score = float(scores["total_score"])

        # -------------------------------------------------
        # STEP 1: Minimum suspicion threshold
        # -------------------------------------------------

        if new_score < MIN_SUSPICION_SCORE:
            return "SKIP"

        # -------------------------------------------------
        # STEP 2: Check review status
        # -------------------------------------------------

        if record.reviewedBy is not None:
            return "INSERT_NEW"

        # -------------------------------------------------
        # STEP 3: Compare existing and new suspicion scores
        # -------------------------------------------------

        existing_score = float(record.suspicion_score or 0)

        if new_score <= existing_score:
            return "SKIP"

        # -------------------------------------------------
        # STEP 4: Update existing unreviewed record
        # -------------------------------------------------

        record.homeLatitude = contract.homeLatitude
        record.homeLongitude = contract.homeLongitude

        record.SourceType = payload.sourceFeature

        record.SourceId = payload.feature_id

        record.spentTimeSec = payload.delay_time

        record.distanceToCaseLocation = round(
            nearest_distance_m,
            2,
        )

        record.requiredVisitTimeSec = scores[
            "required_visit_time"
        ]

        record.isOnRoute = scores["is_on_route"]
        record.wasPlanned = scores["was_planned"]

        record.distanceScore = scores["nearest_dist_score"]
        record.durationScore = scores["osrm_time_score"]
        record.paymentDueScore = scores["payment_due_score"]
        record.visitHistoryScore = scores["visit_history_score"]
        record.priorityScore = scores["priority_score"]

        record.suspicion_score = new_score
        record.suspicion_level = scores["suspicion_level"]

        record.suspicionReason = reason

        record.algorithmVersion = ALGORITHM_VERSION

        record.updated_at = now

        return "UPDATE"

    # =========================================================
    # 12. CREATE NEW RECORD
    # =========================================================

    @staticmethod
    def _create_suspicious_record(
        person_id: int,
        visit_date: date,
        case_id: int,
        contract: LtoAssignContract,
        payload: SuspiciousClientDetectRequest,
        nearest_distance_m: float,
        scores: dict[str, Any],
        reason: dict,
        now: datetime,
    ) -> LTOSuspiciousClient:

        return LTOSuspiciousClient(
            personId=person_id,
            visitDate=visit_date,
            caseId=case_id,

            homeLatitude=contract.homeLatitude,
            homeLongitude=contract.homeLongitude,

            SourceType=payload.sourceFeature,
            SourceId=payload.feature_id,

            spentTimeSec=payload.delay_time,

            distanceToCaseLocation=round(
                nearest_distance_m,
                2,
            ),

            requiredVisitTimeSec=scores[
                "required_visit_time"
            ],

            isOnRoute=scores["is_on_route"],
            wasPlanned=scores["was_planned"],

            distanceScore=scores[
                "nearest_dist_score"
            ],

            durationScore=scores[
                "osrm_time_score"
            ],

            paymentDueScore=scores[
                "payment_due_score"
            ],

            visitHistoryScore=scores[
                "visit_history_score"
            ],

            priorityScore=scores[
                "priority_score"
            ],

            suspicion_score=scores[
                "total_score"
            ],

            suspicion_level=scores[
                "suspicion_level"
            ],

            suspicionReason=reason,

            algorithmVersion=ALGORITHM_VERSION,

            reviewStatus="PENDING",

            created_at=now,
            updated_at=now,
        )

    # =========================================================
    # 13. MAIN DETECTION PIPELINE
    # =========================================================

    async def detect_and_save(
        self,
        payload: SuspiciousClientDetectRequest,
        auto_commit: bool = True,
    ) -> dict[str, Any]:

        person_id = payload.personId
        visit_date = payload.visitDate

        feature_type = self._normalize_feature_type(
            payload.feature_type
        )

        start_dt, end_dt = get_myanmar_day_range(
            visit_date
        )

        try:

            # -------------------------------------------------
            # STEP 1: Resolve travel mode
            # -------------------------------------------------

            raw_mode = await self._resolve_staff_travel_mode(
                payload
            )

            (
                travel_mode,
                speed_mps,
                osrm_base_url,
                osrm_profile,
            ) = self.osrm._resolve_travel_profile(
                raw_mode
            )

            buffer_radius_m = self._calculate_buffer_radius(
                speed_mps=speed_mps,
                delay_time_sec=payload.delay_time,
            )

            # -------------------------------------------------
            # STEP 2: Build feature geometry
            # -------------------------------------------------

            wkt_geom = self._build_wkt_geometry(
                payload
            )

            # -------------------------------------------------
            # STEP 3: Query spatial candidates
            # -------------------------------------------------

            if feature_type == "POINT":

                buffer_rows = (
                    await self._query_contracts_in_point_buffer(
                        person_id=person_id,
                        longitude=payload.longitude,
                        latitude=payload.latitude,
                        buffer_radius_m=buffer_radius_m,
                    )
                )

            elif feature_type == "LINESTRING":

                buffer_rows = (
                    await self._query_contracts_in_linestring_buffer(
                        person_id=person_id,
                        wkt_geom=wkt_geom,
                        buffer_radius_m=buffer_radius_m,
                    )
                )

            else:

                raise ValueError(
                    f"Unsupported feature type: {feature_type}"
                )

            # -------------------------------------------------
            # STEP 4: Deduplicate candidates
            # -------------------------------------------------

            contracts_by_case = (
                self._deduplicate_candidates(
                    buffer_rows
                )
            )

            contracts_in_buffer_count = len(
                contracts_by_case
            )

            # -------------------------------------------------
            # STEP 5: Exclude submitted visits
            # -------------------------------------------------

            raw_submitted_ids = (
                await self.suspi_repo.get_submitted_case_ids(
                    person_id=person_id,
                    start_dt=start_dt,
                    end_dt=end_dt,
                )
            )

            submitted_case_ids = {
                int(case_id)
                for case_id in (raw_submitted_ids or [])
                if case_id is not None
            }

            candidate_cases = {
                case_id: data
                for case_id, data in contracts_by_case.items()
                if case_id not in submitted_case_ids
            }

            if not candidate_cases:

                return {
                    "status": "completed",
                    "personId": person_id,
                    "visitDate": visit_date,
                    "feature_id": payload.feature_id,
                    "feature_type": feature_type,
                    "travelMode": travel_mode,
                    "delay_time_sec": payload.delay_time,
                    "buffer_radius_m": round(
                        buffer_radius_m,
                        2,
                    ),
                    "contractsInBufferCount": (
                        contracts_in_buffer_count
                    ),
                    "candidateCount": 0,
                    "createdCount": 0,
                    "updatedCount": 0,
                    "suspiciousClients": [],
                }

            # -------------------------------------------------
            # STEP 6: Load planned stop evidence
            # -------------------------------------------------

            (
                planned_seq_by_case,
                required_time_by_case,
            ) = await self._load_planned_stop_evidence(
                person_id=person_id,
                visit_date=visit_date,
            )

            (
                min_collected_seq,
                max_collected_seq,
            ) = self._calculate_route_sequence_evidence(
                submitted_case_ids=submitted_case_ids,
                planned_seq_by_case=planned_seq_by_case,
            )

            # -------------------------------------------------
            # STEP 7: Load historical visit counts
            # -------------------------------------------------

            candidate_ids = list(
                candidate_cases.keys()
            )

            history_count_by_case = (
                await self.suspi_repo.get_historical_visit_counts(
                    case_ids=candidate_ids,
                    before_dt=start_dt,
                )
            )

            history_count_by_case = (
                history_count_by_case or {}
            )

            # -------------------------------------------------
            # STEP 8: Load existing suspicious records
            # -------------------------------------------------

            existing_by_case = (
                await self._load_existing_records(
                    person_id=person_id,
                    visit_date=visit_date,
                    case_ids=candidate_ids,
                )
            )
            # -------------------------------------------------
            # STEP 8.5: Batch OSRM Table calculation
            # -------------------------------------------------
            #
            # POINT candidates normally share one nearest point.
            # LINESTRING candidates can have different nearest points.
            # The helper handles both cases and preserves each candidate's
            # original nearest-point -> client-home routing pair.

            osrm_results = await self.osrm._get_osrm_table_distance_duration(
                candidate_cases=candidate_cases,
                osrm_base_url=osrm_base_url,
                osrm_profile=osrm_profile,
                fallback_speed_mps=speed_mps,
                batch_size=50,
            )

            # -------------------------------------------------
            # STEP 9: Prepare upsert
            # -------------------------------------------------

            now = now_myanmar()

            created_count = 0
            updated_count = 0

            saved_records = []

            # -------------------------------------------------
            # STEP 10: Evaluate each candidate
            # -------------------------------------------------

            for case_id, candidate in candidate_cases.items():

                (
                    contract,
                    nearest_distance_m,
                    nearest_lon,
                    nearest_lat,
                ) = candidate

                if (
                    contract.homeLongitude is None
                    or contract.homeLatitude is None
                ):
                    continue

                # ---------------------------------------------
                # OSRM Table result
                # ---------------------------------------------

                osrm_result = osrm_results.get(int(case_id))

                if osrm_result is None:
                    logger.warning(
                        "No valid OSRM Table result for caseId=%s; skipping candidate",
                        case_id,
                    )
                    continue

                osrm_distance_m, osrm_duration_sec = osrm_result

                # ---------------------------------------------
                # Scoring
                # ---------------------------------------------

                scores = self._calculate_suspicion_scores(
                    contract=contract,
                    case_id=case_id,
                    nearest_distance_m=nearest_distance_m,
                    osrm_duration_sec=osrm_duration_sec,
                    delay_time_sec=payload.delay_time,
                    visit_date=visit_date,
                    planned_seq_by_case=planned_seq_by_case,
                    required_time_by_case=required_time_by_case,
                    min_collected_seq=min_collected_seq,
                    max_collected_seq=max_collected_seq,
                    history_count_by_case=history_count_by_case,
                )

                # ---------------------------------------------
                # Reason payload
                # ---------------------------------------------

                reason = {
                    "featureType": feature_type,
                    "featureId": payload.feature_id,
                    "travelMode": travel_mode,
                    "bufferRadiusM": round(
                        buffer_radius_m,
                        2,
                    ),
                    "osrmDistanceM": round(
                        osrm_distance_m,
                        2,
                    ),
                    "osrmDurationSec": round(
                        osrm_duration_sec,
                        2,
                    ),
                    "nearestDistanceM": round(
                        nearest_distance_m,
                        2,
                    ),
                    "nearestPoint": {
                        "longitude": nearest_lon,
                        "latitude": nearest_lat,
                    },
                    "delayTimeSec": payload.delay_time,
                    **scores["reason"],
                }

                # ---------------------------------------------
                # Update or insert
                # ---------------------------------------------

                existing_record = existing_by_case.get(
                    case_id
                )        
                
                # -------------------------------------------------
                # STEP 10: Evaluate and save suspicious records
                # -------------------------------------------------

                new_score = float(scores.get("total_score") or 0)

                # Rule 1: Ignore scores below the minimum threshold
                if new_score < settings.MIN_SUSPICION_SCORE:
                    continue

                if existing_record is not None:

                    action = self._update_suspicious_record(
                        record=existing_record,
                        contract=contract,
                        payload=payload,
                        nearest_distance_m=nearest_distance_m,
                        scores=scores,
                        reason=reason,
                        now=now,
                    )

                    # ---------------------------------------------
                    # Existing record updated successfully
                    # ---------------------------------------------
                    if action == "UPDATE":

                        saved_records.append(existing_record)
                        updated_count += 1

                    # ---------------------------------------------
                    # Existing record was reviewed.
                    # Preserve it and create a new record.
                    # ---------------------------------------------
                    elif action == "INSERT_NEW":

                        new_record = self._create_suspicious_record(
                            person_id=person_id,
                            visit_date=visit_date,
                            case_id=case_id,
                            contract=contract,
                            payload=payload,
                            nearest_distance_m=nearest_distance_m,
                            scores=scores,
                            reason=reason,
                            now=now,
                        )

                        self.db.add(new_record)

                        saved_records.append(new_record)

                        # Update cache to point to the newly created record
                        existing_by_case[case_id] = new_record

                        created_count += 1

                    # ---------------------------------------------
                    # New score is not higher than existing score
                    # Nothing to save
                    # ---------------------------------------------
                    elif action == "SKIP":
                        continue

                    else:
                        raise ValueError(
                            f"Unexpected suspicious record action: {action}"
                        )

                else:

                    # ---------------------------------------------
                    # No existing record: create a new one
                    # ---------------------------------------------
                    new_record = self._create_suspicious_record(
                        person_id=person_id,
                        visit_date=visit_date,
                        case_id=case_id,
                        contract=contract,
                        payload=payload,
                        nearest_distance_m=nearest_distance_m,
                        scores=scores,
                        reason=reason,
                        now=now,
                    )

                    self.db.add(new_record)

                    saved_records.append(new_record)

                    # Keep local cache synchronized
                    existing_by_case[case_id] = new_record

                    created_count += 1


            # -------------------------------------------------
            # STEP 11: Commit or flush
            # -------------------------------------------------

            if auto_commit:

                await self.db.commit()

                for record in saved_records:
                    await self.db.refresh(record)

            else:

                await self.db.flush()

            # -------------------------------------------------
            # STEP 12: Sort results
            # -------------------------------------------------

            saved_records.sort(
                key=lambda record: (
                    record.suspicion_score or 0
                ),
                reverse=True,
            )

            # -------------------------------------------------
            # STEP 13: Return response
            # -------------------------------------------------

            return {
                "status": "success",
                "personId": person_id,
                "visitDate": visit_date,
                "feature_id": payload.feature_id,
                "feature_type": feature_type,
                "travelMode": travel_mode,
                "delay_time_sec": payload.delay_time,
                "buffer_radius_m": round(
                    buffer_radius_m,
                    2,
                ),
                "contractsInBufferCount": (
                    contracts_in_buffer_count
                ),
                "candidateCount": len(candidate_cases),
                "createdCount": created_count,
                "updatedCount": updated_count,
                "suspiciousClients": saved_records,
            }

        except SQLAlchemyError:

            if auto_commit:
                await self.db.rollback()

            logger.exception(
                "Database error in suspicious client detection: "
                "personId=%s visitDate=%s featureId=%s",
                person_id,
                visit_date,
                payload.feature_id,
            )

            raise

        except Exception:

            if auto_commit:
                await self.db.rollback()

            logger.exception(
                "Suspicious client detection failed: "
                "personId=%s visitDate=%s featureId=%s",
                person_id,
                visit_date,
                payload.feature_id,
            )

            raise
