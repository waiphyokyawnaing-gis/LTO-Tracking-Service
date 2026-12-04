from datetime import date, datetime, time, timedelta
from math import atan2, cos, radians, sin, sqrt
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.assign_contract import LtoAssignContract
from app.models.field_visit import FieldVisit
from app.models.route_plan import LtoPlanStop
from app.models.suspicious_clients import LTOSuspiciousClient
from app.schemas.suspicious_client import SuspiciousClientDetectRequest

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone   

ALGORITHM_VERSION = "v1.0.0"

# Buffer radius safety bounds (meters)
MIN_BUFFER_RADIUS_M = 50.0
MAX_BUFFER_RADIUS_M = 3000.0


class SuspiciousClientDetectionService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # =========================================================
    # 1. TRAVEL MODE -> SPEED (m/s) & OSRM ENDPOINT
    # =========================================================
    def _resolve_travel_profile(self, raw_mode: str | None) -> tuple[str, float, str, str]:
        """
        Returns: (normalized_code, speed_m_per_sec, osrm_base_url, osrm_profile)
        """
        mode = (raw_mode or "WLK").strip().upper()

        if mode in {"CAR", "DRV", "MOT", "MTR", "VEH"}:
            return mode, 8.33, settings.OSRM_CAR_URL.rstrip("/"), "driving"   # ~30 km/h
        if mode in {"BIC", "BIK", "CYC"}:
            return mode, 4.17, settings.OSRM_BICYCLE_URL.rstrip("/"), "bike"  # ~15 km/h

        # Default: Walking / Foot (WLK, FOT, etc.)
        return mode, 1.39, settings.OSRM_FOOT_URL.rstrip("/"), "foot"        # ~5 km/h

    async def _get_staff_travel_mode(
        self,
        person_id: int,
        visit_date: date,
        override_mode: str | None = None,
    ) -> str:
        if override_mode:
            return override_mode.strip().upper()

        stmt = (
            select(LtoPlanStop.travelMode)
            .where(
                LtoPlanStop.planBy == person_id,
                LtoPlanStop.planDate == visit_date,
                LtoPlanStop.travelMode.is_not(None),
            )
            .order_by(LtoPlanStop.sequenceNo.asc())
            .limit(1)
        )
        result = await self.db.execute(stmt)
        mode = result.scalar_one_or_none()
        return (mode or "WLK").strip().upper()

    # =========================================================
    # 2. BUILD WKT GEOMETRY & BUFFER RADIUS
    # =========================================================
    @staticmethod
    def _build_wkt_geometry(payload: SuspiciousClientDetectRequest) -> str:
        if payload.feature_type == "POINT":
            return f"POINT({payload.longitude} {payload.latitude})"

        coords_text = ", ".join(
            f"{float(coord[0])} {float(coord[1])}"
            for coord in (payload.coordinates or [])
        )
        return f"LINESTRING({coords_text})"

    @staticmethod
    def _parse_point_wkt(point_wkt: str) -> tuple[float, float]:
        # Parses "POINT(lon lat)" -> (lon, lat)
        inner = point_wkt.replace("POINT(", "").replace(")", "").strip()
        lon_str, lat_str = inner.split()
        return float(lon_str), float(lat_str)

    @staticmethod
    def _haversine_meters(
        lon1: float, lat1: float, lon2: float, lat2: float
    ) -> float:
        r = 6371000.0
        dlat = radians(lat2 - lat1)
        dlon = radians(lon2 - lon1)
        a = (
            sin(dlat / 2) ** 2
            + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
        )
        return r * 2 * atan2(sqrt(a), sqrt(1 - a))

    # =========================================================
    # 3. OSRM ROAD DISTANCE & DURATION
    # =========================================================
    async def _get_osrm_distance_duration(
        self,
        origin_lon: float,
        origin_lat: float,
        dest_lon: float,
        dest_lat: float,
        osrm_base_url: str,
        osrm_profile: str,
        fallback_speed_mps: float,
    ) -> tuple[float, float]:
        url = (
            f"{osrm_base_url}/route/v1/{osrm_profile}/"
            f"{origin_lon},{origin_lat};{dest_lon},{dest_lat}"
        )
        params = {"overview": "false", "steps": "false"}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()

            if data.get("code") == "Ok" and data.get("routes"):
                route = data["routes"][0]
                return float(route["distance"]), float(route["duration"])
        except Exception:
            pass

        # Fallback to Haversine estimate if OSRM has no road segment
        straight_m = self._haversine_meters(origin_lon, origin_lat, dest_lon, dest_lat)
        est_duration_sec = straight_m / max(fallback_speed_mps, 0.5)
        return straight_m, est_duration_sec

    # =========================================================
    # 4. SCORING FUNCTIONS (MATCHING SCORING TABLE)
    # =========================================================
    @staticmethod
    def _score_osrm_travel_time(duration_sec: float) -> float:
        """
        Spatial Evidence (25 pts):
        <= 1 min: 25 | >1-2 min: 18 | >2-3 min: 10 | >3-5 min: 5 | >5 min: 0
        """
        if duration_sec <= 60:
            return 25.0
        if duration_sec <= 120:
            return 18.0
        if duration_sec <= 180:
            return 10.0
        if duration_sec <= 300:
            return 5.0
        return 0.0

    @staticmethod
    def _score_distance_from_feature(distance_m: float) -> float:
        """
        Spatial Evidence (15 pts):
        <= 20 m: 15 | >20-50 m: 10 | >50-100 m: 5 | >100 m: 0
        """
        if distance_m <= 20:
            return 15.0
        if distance_m <= 50:
            return 10.0
        if distance_m <= 100:
            return 5.0
        return 0.0

    @staticmethod
    def _score_delay_duration(delay_sec: float) -> float:
        """
        Behavioral Evidence (10 pts):
        > 10 min: 10 | 5-10 min: 7 | 2-5 min: 4 | < 2 min: 0
        """
        if delay_sec > 600:
            return 10.0
        if delay_sec >= 300:
            return 7.0
        if delay_sec >= 120:
            return 4.0
        return 0.0

    @staticmethod
    def _score_priority(priority: int | None) -> int:
        """
        Business Evidence (8 pts):
        1 -> 8 | 2 -> 6 | 3 -> 4 | 4 -> 2 | 5 -> 0
        """
        mapping = {1: 8, 2: 6, 3: 4, 4: 2, 5: 0}
        return mapping.get(priority or 5, 0)

    @staticmethod
    def _score_payment_due(due_date: datetime | None, visit_date: date) -> tuple[int, str]:
        """
        Business Evidence (7 pts):
        Overdue: 7 | Due Today: 5 | Due within 3 days: 3 | Not Due: 0
        """
        if due_date is None:
            return 0, "NOT_DUE"

        due_day = due_date.date()
        days_diff = (due_day - visit_date).days

        if days_diff < 0:
            return 7, "OVERDUE"
        if days_diff == 0:
            return 5, "DUE_TODAY"
        if days_diff <= 3:
            return 3, "DUE_WITHIN_3_DAYS"
        return 0, "NOT_DUE"

    @staticmethod
    def _score_visit_history(past_visit_count: int) -> tuple[int, str]:
        """
        Business Evidence (5 pts):
        Frequently collected (>=3): 5 | Occasionally collected (1-2): 2 | Rarely (0): 0
        """
        if past_visit_count >= 3:
            return 5, "FREQUENTLY_COLLECTED"
        if past_visit_count >= 1:
            return 2, "OCCASIONALLY_COLLECTED"
        return 0, "RARELY_COLLECTED"

    @staticmethod
    def _classify_suspicion_level(total_score: float) -> str:
        # Max total score = 90 (40 Spatial + 30 Behavioral + 20 Business)
        if total_score >= 70:
            return "CRITICAL"
        if total_score >= 50:
            return "HIGH"
        if total_score >= 30:
            return "MEDIUM"
        return "LOW"

    # =========================================================
    # 5. MAIN DETECTION + SCORING + UPSERT PIPELINE
    # =========================================================
    async def detect_and_save(
        self,
        payload: SuspiciousClientDetectRequest,
    ) -> dict[str, Any]:
        person_id = payload.personId
        visit_date = payload.visitDate

        start_dt = datetime.combine(visit_date, time.min)
        end_dt = start_dt + timedelta(days=1)

        # Step 1: Resolve staff travel mode & buffer distance
        raw_mode = await self._get_staff_travel_mode(
            person_id=person_id,
            visit_date=visit_date,
            override_mode=payload.travelMode,
        )
        travel_mode, speed_mps, osrm_base_url, osrm_profile = (
            self._resolve_travel_profile(raw_mode)
        )

        raw_buffer_m = speed_mps * payload.delay_time
        buffer_radius_m = min(max(raw_buffer_m, MIN_BUFFER_RADIUS_M), MAX_BUFFER_RADIUS_M)

        # Step 2: Build PostGIS Buffer Polygon & query AssignContract inside buffer
        wkt_geom = self._build_wkt_geometry(payload)
        ref_geom = func.ST_GeomFromText(wkt_geom, 4326)
        client_point = func.ST_SetSRID(
            func.ST_MakePoint(
                LtoAssignContract.homeLongitude,
                LtoAssignContract.homeLatitude,
            ),
            4326,
        )
        buffer_polygon = func.ST_Buffer(cast(ref_geom, Geography), buffer_radius_m)

        contracts_stmt = select(
            LtoAssignContract,
            func.ST_Distance(cast(client_point, Geography), cast(ref_geom, Geography)).label(
                "nearest_distance_m"
            ),
            func.ST_AsText(func.ST_ClosestPoint(ref_geom, client_point)).label(
                "nearest_point_wkt"
            ),
        ).where(
            LtoAssignContract.assignedTo == person_id,
            LtoAssignContract.caseId.is_not(None),
            LtoAssignContract.homeLatitude.is_not(None),
            LtoAssignContract.homeLongitude.is_not(None),
            func.ST_Intersects(cast(client_point, Geography), buffer_polygon),
        )

        contracts_result = await self.db.execute(contracts_stmt)
        buffer_rows = contracts_result.all()

        # Deduplicate contracts by caseId (keep closest if duplicate contract rows exist)
        contracts_by_case: dict[int, tuple[LtoAssignContract, float, str]] = {}
        for contract, dist_m, nearest_wkt in buffer_rows:
            cid = int(contract.caseId)
            dist_val = float(dist_m or 0.0)
            if cid not in contracts_by_case or dist_val < contracts_by_case[cid][1]:
                contracts_by_case[cid] = (contract, dist_val, nearest_wkt)

        contracts_in_buffer_count = len(contracts_by_case)

        # Step 3: Find caseIds already submitted in FieldVisit on visitDate & exclude them
        submitted_stmt = (
            select(FieldVisit.caseId)
            .where(
                FieldVisit.submitBy == person_id,
                FieldVisit.createdAt >= start_dt,
                FieldVisit.createdAt < end_dt,
            )
            .distinct()
        )
        submitted_result = await self.db.execute(submitted_stmt)
        submitted_case_ids = {int(cid) for cid in submitted_result.scalars().all() if cid is not None}

        candidate_cases = {
            cid: data
            for cid, data in contracts_by_case.items()
            if cid not in submitted_case_ids
        }

        if not candidate_cases:
            return {
                "status": "completed",
                "personId": person_id,
                "visitDate": visit_date,
                "feature_id": payload.feature_id,
                "feature_type": payload.feature_type,
                "travelMode": travel_mode,
                "delay_time_sec": payload.delay_time,
                "buffer_radius_m": round(buffer_radius_m, 2),
                "contractsInBufferCount": contracts_in_buffer_count,
                "candidateCount": 0,
                "createdCount": 0,
                "updatedCount": 0,
                "suspiciousClients": [],
            }

        # Step 4: Load Planned Stops & Sequence for Behavioral Evidence
        plan_stops_stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.planBy == person_id,
                LtoPlanStop.planDate == visit_date,
                LtoPlanStop.caseId.is_not(None),
            )
            .order_by(LtoPlanStop.sequenceNo.asc())
        )
        plan_stops_result = await self.db.execute(plan_stops_stmt)
        plan_stops = list(plan_stops_result.scalars().all())

        planned_seq_by_case: dict[int, int] = {}
        required_time_by_case: dict[int, float] = {}
        for stop in plan_stops:
            try:
                stop_case_id = int(str(stop.caseId).strip())
                planned_seq_by_case[stop_case_id] = stop.sequenceNo
                required_time_by_case[stop_case_id] = float(stop.visitDuration_sec or 0)
            except (TypeError, ValueError):
                continue

        collected_sequences = [
            planned_seq_by_case[cid]
            for cid in submitted_case_ids
            if cid in planned_seq_by_case
        ]
        min_collected_seq = min(collected_sequences) if collected_sequences else None
        max_collected_seq = max(collected_sequences) if collected_sequences else None

        # Step 5: Load Historical FieldVisits (before visitDate) for Visit History Score
        candidate_ids_list = list(candidate_cases.keys())
        history_stmt = (
            select(FieldVisit.caseId, func.count(FieldVisit.id))
            .where(
                FieldVisit.caseId.in_(candidate_ids_list),
                FieldVisit.createdAt < start_dt,
            )
            .group_by(FieldVisit.caseId)
        )
        history_result = await self.db.execute(history_stmt)
        history_count_by_case = {
            int(cid): int(cnt) for cid, cnt in history_result.all() if cid is not None
        }

        # Step 6: Evaluate OSRM, Calculate Scores, and Upsert LTOSuspiciousClient
        now = datetime.now(TIMEZONE).replace(tzinfo=None)
        created_count = 0
        updated_count = 0
        saved_records: list[LTOSuspiciousClient] = []

        for case_id, (contract, nearest_distance_m, nearest_point_wkt) in candidate_cases.items():
            origin_lon, origin_lat = self._parse_point_wkt(nearest_point_wkt)
            dest_lon = float(contract.homeLongitude)
            dest_lat = float(contract.homeLatitude)

            osrm_distance_m, osrm_duration_sec = await self._get_osrm_distance_duration(
                origin_lon=origin_lon,
                origin_lat=origin_lat,
                dest_lon=dest_lon,
                dest_lat=dest_lat,
                osrm_base_url=osrm_base_url,
                osrm_profile=osrm_profile,
                fallback_speed_mps=speed_mps,
            )

            # --- Spatial Evidence (40) ---
            osrm_time_score = self._score_osrm_travel_time(osrm_duration_sec)
            nearest_dist_score = self._score_distance_from_feature(nearest_distance_m)
            spatial_total = osrm_time_score + nearest_dist_score

            # --- Behavioral Evidence (30) ---
            delay_score = self._score_delay_duration(payload.delay_time)

            was_planned = case_id in planned_seq_by_case
            planned_route_score = 8.0 if was_planned else 0.0

            in_between_sequence = False
            if (
                was_planned
                and min_collected_seq is not None
                and max_collected_seq is not None
            ):
                client_seq = planned_seq_by_case[case_id]
                in_between_sequence = min_collected_seq < client_seq < max_collected_seq

            route_sequence_score = 12.0 if in_between_sequence else 0.0
            behavioral_total = delay_score + planned_route_score + route_sequence_score

            # --- Business Evidence (20) ---
            priority_score = self._score_priority(contract.businessPriority)
            payment_due_score, due_label = self._score_payment_due(
                contract.dueDate, visit_date
            )
            past_visits = history_count_by_case.get(case_id, 0)
            visit_history_score, history_label = self._score_visit_history(past_visits)
            business_total = priority_score + payment_due_score + visit_history_score

            # --- Total Score & Classification ---
            total_score = round(spatial_total + behavioral_total + business_total, 2)
            suspicion_level = self._classify_suspicion_level(total_score)
            is_on_route = was_planned or (nearest_distance_m <= 100.0)

            reason_payload = {
                "featureType": payload.feature_type,
                "featureId": payload.feature_id,
                "travelMode": travel_mode,
                "bufferRadiusM": round(buffer_radius_m, 2),
                "osrmDistanceM": round(osrm_distance_m, 2),
                "osrmDurationSec": round(osrm_duration_sec, 2),
                "nearestDistanceM": round(nearest_distance_m, 2),
                "delayTimeSec": payload.delay_time,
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
            }

            # Step 7: Upsert check by (personId, visitDate, caseId)
            existing_stmt = select(LTOSuspiciousClient).where(
                LTOSuspiciousClient.personId == person_id,
                LTOSuspiciousClient.visitDate == visit_date,
                LTOSuspiciousClient.caseId == case_id,
            )
            existing_result = await self.db.execute(existing_stmt)
            existing_record = existing_result.scalar_one_or_none()

            if existing_record is not None:
                existing_record.homeLatitude = contract.homeLatitude
                existing_record.homeLongitude = contract.homeLongitude
                existing_record.SourceType = payload.feature_type
                existing_record.SourceId = payload.feature_id
                existing_record.spentTimeSec = payload.delay_time
                existing_record.distanceToCaseLocation = round(nearest_distance_m, 2)
                existing_record.requiredVisitTimeSec = required_time_by_case.get(case_id)
                existing_record.isOnRoute = is_on_route
                existing_record.wasPlanned = was_planned
                existing_record.distanceScore = nearest_dist_score
                existing_record.durationScore = osrm_time_score
                existing_record.paymentDueScore = payment_due_score
                existing_record.visitHistoryScore = visit_history_score
                existing_record.priorityScore = priority_score
                existing_record.suspicion_score = total_score
                existing_record.suspicion_level = suspicion_level
                existing_record.suspicionReason = reason_payload
                existing_record.algorithmVersion = ALGORITHM_VERSION
                existing_record.updated_at = now

                saved_records.append(existing_record)
                updated_count += 1
            else:
                new_record = LTOSuspiciousClient(
                    personId=person_id,
                    visitDate=visit_date,
                    caseId=case_id,
                    homeLatitude=contract.homeLatitude,
                    homeLongitude=contract.homeLongitude,
                    SourceType=payload.feature_type,
                    SourceId=payload.feature_id,
                    spentTimeSec=payload.delay_time,
                    distanceToCaseLocation=round(nearest_distance_m, 2),
                    requiredVisitTimeSec=required_time_by_case.get(case_id),
                    isOnRoute=is_on_route,
                    wasPlanned=was_planned,
                    distanceScore=nearest_dist_score,
                    durationScore=osrm_time_score,
                    paymentDueScore=payment_due_score,
                    visitHistoryScore=visit_history_score,
                    priorityScore=priority_score,
                    suspicion_score=total_score,
                    suspicion_level=suspicion_level,
                    suspicionReason=reason_payload,
                    algorithmVersion=ALGORITHM_VERSION,
                    reviewStatus="PENDING",
                    created_at=now,
                    updated_at=now,
                )
                self.db.add(new_record)
                saved_records.append(new_record)
                created_count += 1

        await self.db.commit()
        for rec in saved_records:
            await self.db.refresh(rec)

        saved_records.sort(key=lambda r: r.suspicion_score, reverse=True)

        return {
            "status": "success",
            "personId": person_id,
            "visitDate": visit_date,
            "feature_id": payload.feature_id,
            "feature_type": payload.feature_type,
            "travelMode": travel_mode,
            "delay_time_sec": payload.delay_time,
            "buffer_radius_m": round(buffer_radius_m, 2),
            "contractsInBufferCount": contracts_in_buffer_count,
            "candidateCount": len(candidate_cases),
            "createdCount": created_count,
            "updatedCount": updated_count,
            "suspiciousClients": saved_records,
        }