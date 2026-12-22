import logging
from datetime import date, datetime, time, timedelta
from typing import Optional

from geoalchemy2.shape import to_shape
from pyproj import Geod
from shapely.geometry import LineString, MultiLineString, mapping
from shapely.ops import linemerge, transform, unary_union
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import TrackingRouteStatus
from app.models.field_visit import FieldVisit
from app.models.route_plan import LtoPlanRouteSegment, LtoPlanStop
from app.models.tracking_route import DailyRoute
from app.schemas.plan_vs_actual import (
    ComparisonMapLayers,
    MultiLineStringGeometry,
    PlanVsActualResponse,
    PlanVsActualSummary,
    SubmitLocationInfo,
    VisitComparisonItem,
)

logger = logging.getLogger(__name__)
GEOD = Geod(ellps="WGS84")


class PlanVsActualService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def compare(
        self,
        person_tracked: int,
        target_date: date,
        overlap_buffer_m: float = 30.0,
    ) -> PlanVsActualResponse:
        day_start = datetime.combine(target_date, time.min)
        day_end = day_start + timedelta(days=1)

        # 1. Fetch Plan Stops (CONTRACT stops only: stopType == 1)
        plan_stops = await self._get_plan_stops(person_tracked, target_date)
        route_plan_id = plan_stops[0].routePlanId if plan_stops else None

        contract_stops = [s for s in plan_stops if s.stopType == 1 and s.caseId is not None]
        plan_by_case: dict[int, LtoPlanStop] = {
            int(s.caseId): s for s in contract_stops
        }
        plan_case_ids = set(plan_by_case.keys())

        # 2. Fetch Plan Route Segments
        plan_segments = (
            await self._get_plan_segments(route_plan_id)
            if route_plan_id is not None
            else []
        )

        # 3. Fetch Actual DailyRoute (CONTINUOUS only)
        actual_routes = await self._get_daily_continuous_routes(
            person_tracked, day_start, day_end
        )
        if route_plan_id is None and actual_routes:
            route_plan_id = actual_routes[0].routePlanId

        # 4. Fetch Actual Field Visits (ordered by submitTimestamp)
        visits = await self._get_field_visits(person_tracked, day_start, day_end)

        # 5. Build Comparison List & Case Statistics
        visit_items: list[VisitComparisonItem] = []
        actual_case_ids: set[int] = set()
        matched_sequence_pairs: list[int] = []

        for idx, visit in enumerate(visits, start=1):
            case_id = int(visit.caseId)
            actual_case_ids.add(case_id)

            plan_stop = plan_by_case.get(case_id)
            is_in_plan = plan_stop is not None

            if plan_stop is not None:
                matched_sequence_pairs.append(plan_stop.sequenceNo)

            visit_items.append(
                VisitComparisonItem(
                    visit_id=visit.id,
                    journal_id=visit.journalId,
                    case_id=case_id,
                    submit_sequence_no=idx,
                    plan_sequence_no=plan_stop.sequenceNo if plan_stop else None,
                    is_in_plan=is_in_plan,
                    plan_stop_id=visit.planStopId or (plan_stop.planStopId if plan_stop else None),
                    collection_type=visit.collectionType,
                    photo_status=visit.photoStatus,
                    submission_status=visit.submissionStatus,
                    collection_status=visit.collectionStatus,
                    photo_url=visit.url,
                    plan_latitude=plan_stop.planLatitude if plan_stop else None,
                    plan_longitude=plan_stop.planLongitude if plan_stop else None,
                    submit_location=SubmitLocationInfo(
                        latitude=visit.submitLatitude,
                        longitude=visit.submitLongitude,
                        accuracy=visit.submitAccuracy,
                        timestamp=visit.submitTimestamp,
                    ),
                    home_submit_distance_m=visit.homeSubmitDistance_m,
                )
            )

        matched_case_ids = plan_case_ids & actual_case_ids
        unplanned_case_ids = actual_case_ids - plan_case_ids
        missed_case_ids = plan_case_ids - actual_case_ids

        plan_count = len(plan_case_ids)
        actual_count = len(visits)
        matched_count = len(matched_case_ids)
        unplanned_count = len(unplanned_case_ids)
        missed_count = len(missed_case_ids)

        # Sequence adherence (count how many matched visits are in strictly increasing plan order)
        in_sequence_count = 0
        last_plan_seq = -1
        for seq in matched_sequence_pairs:
            if seq >= last_plan_seq:
                in_sequence_count += 1
                last_plan_seq = seq

        # 6. Distance & Elapsed Time Metrics
        plan_distance_m = sum(float(seg.distance_m or 0.0) for seg in plan_segments)
        actual_distance_m = sum(float(r.distance_m or 0.0) for r in actual_routes)
        distance_variance_m = actual_distance_m - plan_distance_m
        distance_variance_pct = (
            round((distance_variance_m / plan_distance_m) * 100.0, 2)
            if plan_distance_m > 0
            else 0.0
        )

        plan_travel_sec = sum(float(seg.duration_sec or 0.0) for seg in plan_segments)
        plan_visit_sec = sum(float(s.visitDuration_sec or 0.0) for s in contract_stops)
        plan_elapsed_time_sec = plan_travel_sec + plan_visit_sec

        actual_route_moving_time_sec = sum(
            float(r.actual_moving_time_sec or 0.0) for r in actual_routes
        )
        actual_visit_elapsed_time_sec = 0.0
        if len(visits) >= 2:
            actual_visit_elapsed_time_sec = max(
                (visits[-1].submitTimestamp - visits[0].submitTimestamp).total_seconds(),
                0.0,
            )

        # 7. Geometry Layers & Route Overlap Calculation
        plan_lines = self._extract_lines([s.geom for s in plan_segments])
        actual_lines = self._extract_lines([r.route_geom for r in actual_routes])

        plan_multi = self._to_multilinestring(plan_lines)
        actual_multi = self._to_multilinestring(actual_lines)

        overlap_multi, overlap_distance_m = self._compute_route_overlap(
            plan_multi=plan_multi,
            actual_multi=actual_multi,
            buffer_m=overlap_buffer_m,
        )

        route_overlap_ratio_pct = (
            round(min((overlap_distance_m / plan_distance_m) * 100.0, 100.0), 2)
            if plan_distance_m > 0
            else 0.0
        )

        # 8. Build Summary & Response
        summary = PlanVsActualSummary(
            person_tracked=person_tracked,
            target_date=target_date,
            route_plan_id=route_plan_id,
            plan_case_id_count=plan_count,
            actual_visit_count=actual_count,
            matched_case_id_count=matched_count,
            unplanned_visit_count=unplanned_count,
            missed_plan_case_count=missed_count,
            plan_compliance_rate_pct=(
                round((matched_count / plan_count) * 100.0, 2) if plan_count > 0 else 0.0
            ),
            unplanned_visit_rate_pct=(
                round((unplanned_count / len(actual_case_ids)) * 100.0, 2)
                if actual_case_ids
                else 0.0
            ),
            plan_distance_m=round(plan_distance_m, 2),
            actual_distance_m=round(actual_distance_m, 2),
            distance_variance_m=round(distance_variance_m, 2),
            distance_variance_pct=distance_variance_pct,
            plan_elapsed_time_sec=round(plan_elapsed_time_sec, 2),
            actual_visit_elapsed_time_sec=round(actual_visit_elapsed_time_sec, 2),
            actual_route_moving_time_sec=round(actual_route_moving_time_sec, 2),
            time_variance_sec=round(
                actual_visit_elapsed_time_sec - plan_elapsed_time_sec, 2
            ),
            overlap_buffer_m=overlap_buffer_m,
            overlap_distance_m=round(overlap_distance_m, 2),
            route_overlap_ratio_pct=route_overlap_ratio_pct,
            in_sequence_match_count=in_sequence_count,
        )

        layers = ComparisonMapLayers(
            plan_route_geom=self._to_geojson_model(plan_multi),
            actual_route_geom=self._to_geojson_model(actual_multi),
            overlap_route_geom=self._to_geojson_model(overlap_multi),
        )

        return PlanVsActualResponse(
            summary=summary,
            visits=visit_items,
            layers=layers,
        )

    # =========================================================
    # DB HELPERS
    # =========================================================
    async def _get_plan_stops(
        self, person_tracked: int, target_date: date
    ) -> list[LtoPlanStop]:
        stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.planBy == person_tracked,
                LtoPlanStop.planDate == target_date,
            )
            .order_by(LtoPlanStop.sequenceNo.asc())
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def _get_plan_segments(
        self, route_plan_id: int
    ) -> list[LtoPlanRouteSegment]:
        stmt = (
            select(LtoPlanRouteSegment)
            .where(LtoPlanRouteSegment.routePlanId == route_plan_id)
            .order_by(LtoPlanRouteSegment.sequenceNo.asc())
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def _get_daily_continuous_routes(
        self,
        person_tracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> list[DailyRoute]:
        stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.personTracked == person_tracked,
                DailyRoute.routeStatus == TrackingRouteStatus.CONTINUOUS.value,
                DailyRoute.startTime >= day_start,
                DailyRoute.startTime < day_end,
            )
            .order_by(DailyRoute.startTime.asc())
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def _get_field_visits(
        self,
        person_tracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> list[FieldVisit]:
        stmt = (
            select(FieldVisit)
            .where(
                FieldVisit.submitBy == person_tracked,
                FieldVisit.submitTimestamp >= day_start,
                FieldVisit.submitTimestamp < day_end,
            )
            .order_by(FieldVisit.submitTimestamp.asc())
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    # =========================================================
    # GEOMETRY & OVERLAP HELPERS
    # =========================================================
    @staticmethod
    def _extract_lines(raw_geoms: list) -> list[LineString]:
        lines: list[LineString] = []
        for g in raw_geoms:
            if g is None:
                continue
            try:
                shape = to_shape(g)
                if shape.is_empty:
                    continue
                if shape.geom_type == "LineString" and len(shape.coords) >= 2:
                    lines.append(shape)
                elif shape.geom_type == "MultiLineString":
                    for part in shape.geoms:
                        if not part.is_empty and len(part.coords) >= 2:
                            lines.append(part)
            except Exception:
                logger.exception("Failed to parse geometry for comparison.")
        return lines

    @staticmethod
    def _to_multilinestring(lines: list[LineString]) -> Optional[MultiLineString]:
        if not lines:
            return None
        multi = MultiLineString(lines)
        return None if multi.is_empty else multi

    @staticmethod
    def _to_geojson_model(
        multi: Optional[MultiLineString],
    ) -> Optional[MultiLineStringGeometry]:
        if multi is None or multi.is_empty:
            return None
        return MultiLineStringGeometry.model_validate(mapping(multi))

    @staticmethod
    def _compute_route_overlap(
        plan_multi: Optional[MultiLineString],
        actual_multi: Optional[MultiLineString],
        buffer_m: float = 30.0,
    ) -> tuple[Optional[MultiLineString], float]:
        """
        Intersect actual CONTINUOUS route with buffered plan route
        to return overlapping geometry and geodesic length (meters).
        """
        if plan_multi is None or actual_multi is None:
            return None, 0.0

        # Approximate degree buffer for WGS84 (1 deg ≈ 111,320 m)
        deg_buffer = buffer_m / 111_320.0
        buffered_plan = unary_union(plan_multi).buffer(deg_buffer)
        overlap = actual_multi.intersection(buffered_plan)

        if overlap.is_empty:
            return None, 0.0

        overlap_lines: list[LineString] = []
        if overlap.geom_type == "LineString" and len(overlap.coords) >= 2:
            overlap_lines.append(overlap)
        elif overlap.geom_type == "MultiLineString":
            overlap_lines = [
                ln for ln in overlap.geoms if not ln.is_empty and len(ln.coords) >= 2
            ]
        elif overlap.geom_type == "GeometryCollection":
            for geom in overlap.geoms:
                if geom.geom_type == "LineString" and len(geom.coords) >= 2:
                    overlap_lines.append(geom)
                elif geom.geom_type == "MultiLineString":
                    overlap_lines.extend(
                        [ln for ln in geom.geoms if not ln.is_empty and len(ln.coords) >= 2]
                    )

        if not overlap_lines:
            return None, 0.0

        merged_overlap = MultiLineString(overlap_lines)
        overlap_distance_m = sum(
            GEOD.geometry_length(ln) for ln in overlap_lines
        )
        return merged_overlap, float(overlap_distance_m)