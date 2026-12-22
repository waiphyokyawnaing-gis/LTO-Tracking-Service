import asyncio
import logging
from datetime import date, datetime, time, timedelta
from typing import Optional

from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, MultiLineString, mapping
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import TrackingRouteStatus
from app.models.field_visit import FieldVisit
from app.models.tracking import TrackingCurrent, TrackingHistory
from app.models.tracking_route import DailyRoute
from app.models.stops import LitDelayOfflineTracking
from app.models.route_plan import LtoPlanStop
from app.route_engines.find_route_service import OSRMService
from app.schemas.live_route import (
    BatchLiveRouteResponse,
    LiveRouteLayersSchema,
    LiveRouteResponse,
    LiveRouteSummarySchema,
    MultiLineStringGeometry,
    OpenOfflineSchema,
    RouteGeometryLayerSchema,
    SubmitLocationSchema,
    TrackingCurrentSchema,
    VisitLogItemSchema,
    VisitLogSummarySchema,
)

logger = logging.getLogger(__name__)


class LiveRouteService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.osrm_service = OSRMService()

    # =========================================================
    # 1. SINGLE PERSON LIVE ROUTE
    # =========================================================
    async def get_live_route(
        self,
        personTracked: int,
        target_date: date,
    ) -> LiveRouteResponse:
        day_start = datetime.combine(target_date, time.min)
        day_end = day_start + timedelta(days=1)

        # -----------------------------------------------------
        # Step 1: Fetch existing DailyRoute (CONTINUOUS)
        # -----------------------------------------------------
        existing_routes = await self._get_daily_continuous_routes(
            personTracked=personTracked,
            day_start=day_start,
            day_end=day_end,
        )

        daily_distance = 0.0
        daily_duration = 0.0
        daily_geometries: list[LineString] = []

        start_time: Optional[datetime] = None
        last_saved_end_time: Optional[datetime] = None
        route_plan_id: Optional[int] = None
        route_point_count = 0

        for route in existing_routes:
            if start_time is None or (route.startTime and route.startTime < start_time):
                start_time = route.startTime

            if route.endTime and (
                last_saved_end_time is None or route.endTime > last_saved_end_time
            ):
                last_saved_end_time = route.endTime

            if route_plan_id is None and route.routePlanId is not None:
                route_plan_id = route.routePlanId

            route_point_count += int(route.trackingPointCount or 0)
            daily_distance += float(route.distance_m or 0.0)
            daily_duration += float(route.actual_moving_time_sec or 0.0)

            if route.route_geom is None:
                continue

            try:
                geom = to_shape(route.route_geom)
                if geom.is_empty:
                    continue

                if geom.geom_type == "LineString" and len(geom.coords) >= 2:
                    daily_geometries.append(geom)
                elif geom.geom_type == "MultiLineString":
                    for line in geom.geoms:
                        if not line.is_empty and len(line.coords) >= 2:
                            daily_geometries.append(line)
            except Exception:
                logger.exception(
                    "Failed to parse DailyRoute geometry. routeId=%s",
                    getattr(route, "routeId", None),
                )

        # -----------------------------------------------------
        # Step 2: Fetch new TrackingHistory points (after last DailyRoute endTime)
        # -----------------------------------------------------
        new_points = await self._get_tracking_points_after(
            personTracked=personTracked,
            day_start=day_start,
            day_end=day_end,
            after_time=last_saved_end_time,
        )
        new_points.sort(key=lambda p: p.dtTracked)
        new_point_count = len(new_points)

        valid_times = [p.dtTracked for p in new_points if p.dtTracked is not None]
        end_time = valid_times[-1] if valid_times else last_saved_end_time
        if start_time is None and valid_times:
            start_time = valid_times[0]

        # -----------------------------------------------------
        # Step 3: Build coordinates & generate OSRM route for new points
        # -----------------------------------------------------
        coordinates: list[tuple[float, float]] = []
        for point in new_points:
            lat, lon = point.trackingLatitude, point.trackingLongitude
            if lat is None or lon is None:
                continue
            try:
                lat_f, lon_f = float(lat), float(lon)
            except (TypeError, ValueError):
                continue
            if not (-90 <= lat_f <= 90 and -180 <= lon_f <= 180):
                continue

            coord = (lon_f, lat_f)
            if not coordinates or coordinates[-1] != coord:
                coordinates.append(coord)

        generated_distance = 0.0
        generated_duration = 0.0

        if len(set(coordinates)) >= 2:
            try:
                result = await asyncio.to_thread(
                    self.osrm_service.simple_route,
                    coordinates,
                )
                if result:
                    dist_m = float(result.get("distance") or 0.0)
                    dur_s = float(result.get("duration") or 0.0)
                    geom_dict = result.get("geometry")

                    if (
                        geom_dict
                        and self.osrm_service._is_valid_route_distance(
                            dist_m, coordinates[0], coordinates[-1]
                        )
                    ):
                        gen_coords = geom_dict.get("coordinates", [])
                        if len(gen_coords) >= 2:
                            gen_line = LineString(gen_coords)
                            if not gen_line.is_empty and gen_line.is_valid:
                                daily_geometries.append(gen_line)
                                generated_distance = dist_m
                                generated_duration = dur_s
            except Exception:
                logger.exception(
                    "OSRM live route generation failed. personTracked=%s date=%s",
                    personTracked,
                    target_date,
                )

        # -----------------------------------------------------
        # Step 4: Merge geometries into MultiLineString
        # -----------------------------------------------------
        route_geojson: Optional[MultiLineStringGeometry] = None
        if daily_geometries:
            try:
                merged = MultiLineString(daily_geometries)
                if not merged.is_empty:
                    route_geojson = MultiLineStringGeometry.model_validate(
                        mapping(merged)
                    )
            except Exception:
                logger.exception(
                    "Failed to merge live route geometries. personTracked=%s",
                    personTracked,
                )

        total_distance = round(daily_distance + generated_distance, 2)
        total_duration = round(daily_duration + generated_duration, 2)
        average_speed = (
            round((total_distance / total_duration) * 3.6, 2)
            if total_duration > 0
            else None
        )
        total_point_count = route_point_count + max(new_point_count - 1, 0) if route_point_count > 0 else new_point_count

        # -----------------------------------------------------
        # Step 5: Fetch Map Layers (TrackingCurrent, OpenOffline, FieldVisit)
        # -----------------------------------------------------
        tracking_current = await self._get_tracking_current(
            personTracked=personTracked,
            target_date=target_date,
        )
        open_offline = await self._get_open_offline_events(
            personTracked=personTracked,
            day_start=day_start,
            day_end=day_end,
        )
        submit_locations, visit_summary = await self._get_field_visits_and_summary(
            personTracked=personTracked,
            day_start=day_start,
            day_end=day_end,
        )

        # -----------------------------------------------------
        # Step 6: Assemble Frontend Response
        # -----------------------------------------------------
        route_layer = RouteGeometryLayerSchema(
            routePlanId=route_plan_id,
            startTime=start_time,
            endTime=end_time,
            total_distance_m=total_distance,
            actual_moving_time_sec=total_duration,
            average_speed_kmh=average_speed,
            trackingPointCount=total_point_count,
            route_geom=route_geojson,
        )

        summary = LiveRouteSummarySchema(
            personTracked=personTracked,
            target_date=target_date,
            routePlanId=route_plan_id,
            total_distance_m=total_distance,
            actual_moving_time_sec=total_duration,
            average_speed_kmh=average_speed,
            trackingPointCount=total_point_count,
            open_offline_count=len(open_offline),
            is_currently_offline=len(open_offline) > 0,
            last_tracked_at=(
                tracking_current.dtTracked if tracking_current else end_time
            ),
            visit_summary=visit_summary,
        )

        layers = LiveRouteLayersSchema(
            route=route_layer,
            tracking_current=tracking_current,
            open_offline=open_offline,
            submit_locations=submit_locations,
        )

        return LiveRouteResponse(
            personTracked=personTracked,
            target_date=target_date,
            summary=summary,
            layers=layers,
        )

    # =========================================================
    # 2. BATCH LIVE ROUTE (Multiple personTrackedIds)
    # =========================================================
    async def get_batch_live_routes(
        self,
        personTrackedIds: list[int],
        target_date: date,
    ) -> BatchLiveRouteResponse:
        items: list[LiveRouteResponse] = []

        for person_id in personTrackedIds:
            try:
                item = await self.get_live_route(
                    personTracked=person_id,
                    target_date=target_date,
                )
                items.append(item)
            except Exception:
                logger.exception(
                    "Failed to build live route for personTracked=%s date=%s",
                    person_id,
                    target_date,
                )

        return BatchLiveRouteResponse(
            target_date=target_date,
            totalCount=len(items),
            items=items,
        )

    # =========================================================
    # PRIVATE DB HELPERS
    # =========================================================
    async def _get_daily_continuous_routes(
        self,
        personTracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> list[DailyRoute]:
        stmt = (
            select(DailyRoute)
            .where(
                DailyRoute.personTracked == personTracked,
                DailyRoute.routeStatus == TrackingRouteStatus.CONTINUOUS.value,
                DailyRoute.startTime >= day_start,
                DailyRoute.startTime < day_end,
            )
            .order_by(DailyRoute.startTime.asc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def _get_tracking_points_after(
        self,
        personTracked: int,
        day_start: datetime,
        day_end: datetime,
        after_time: Optional[datetime],
    ) -> list[TrackingHistory]:
        conditions = [
            TrackingHistory.personTracked == personTracked,
            TrackingHistory.dtTracked >= day_start,
            TrackingHistory.dtTracked < day_end,
        ]
        # ယခင် DailyRoute ရဲ့ endTime နဲ့ ဆက်မိအောင် >= သုံးထားပါတယ်
        if after_time is not None:
            conditions.append(TrackingHistory.dtTracked >= after_time)

        stmt = (
            select(TrackingHistory)
            .where(*conditions)
            .order_by(TrackingHistory.dtTracked.asc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def _get_tracking_current(
        self,
        personTracked: int,
        target_date: date,
    ) -> Optional[TrackingCurrentSchema]:
        stmt = select(TrackingCurrent).where(
            TrackingCurrent.personTracked == personTracked
        )
        result = await self.db.execute(stmt)
        current = result.scalar_one_or_none()
        if current is None:
            return None

        # travelMode ကို LtoPlanStop မှ ရှာယူမည် (မရှိပါက None)
        plan_stmt = (
            select(LtoPlanStop.travelMode)
            .where(
                LtoPlanStop.planBy == personTracked,
                LtoPlanStop.planDate == target_date,
                LtoPlanStop.travelMode.isnot(None),
            )
            .limit(1)
        )
        plan_res = await self.db.execute(plan_stmt)
        travel_mode = plan_res.scalar_one_or_none()

        return TrackingCurrentSchema(
            personTracked=current.personTracked,
            currentLatitude=current.currentLatitude,
            currentLongitude=current.currentLongitude,
            trackingAccuracy=current.trackingAccuracy,
            trackingSpeed=current.trackingSpeed,
            trackingHeading=current.trackingHeading,
            batteryPercentage=current.batteryPercentage,
            travelMode=travel_mode,
            dtTracked=current.dtTracked,
            dtUpdated=current.dtUpdated,
        )

    async def _get_open_offline_events(
        self,
        personTracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> list[OpenOfflineSchema]:
        stmt = (
            select(LitDelayOfflineTracking)
            .where(
                LitDelayOfflineTracking.personTracked == personTracked,
                LitDelayOfflineTracking.status == "OPEN",
                LitDelayOfflineTracking.startTime >= day_start,
                LitDelayOfflineTracking.startTime < day_end,
            )
            .order_by(LitDelayOfflineTracking.startTime.desc())
        )
        result = await self.db.execute(stmt)
        rows = result.scalars().all()
        return [OpenOfflineSchema.model_validate(row) for row in rows]

    async def _get_field_visits_and_summary(
        self,
        personTracked: int,
        day_start: datetime,
        day_end: datetime,
    ) -> tuple[list[VisitLogItemSchema], VisitLogSummarySchema]:
        stmt = (
            select(FieldVisit)
            .where(
                FieldVisit.submitBy == personTracked,
                FieldVisit.submitTimestamp >= day_start,
                FieldVisit.submitTimestamp < day_end,
            )
            .order_by(FieldVisit.submitTimestamp.asc())
        )
        result = await self.db.execute(stmt)
        rows = list(result.scalars().all())

        items: list[VisitLogItemSchema] = []
        field_visit_count = 0
        client_paid_count = 0
        cash_collect_count = 0
        photo_count = 0

        for row in rows:
            col_type = (row.collectionType or "").upper()
            if col_type == "FIELD_VISIT":
                field_visit_count += 1
            elif col_type == "CLIENT_PAID":
                client_paid_count += 1
            elif col_type == "CASH_COLLECT":
                cash_collect_count += 1

            if row.url:
                photo_count += 1

            items.append(
                VisitLogItemSchema(
                    id=row.id,
                    journalId=row.journalId,
                    planStopId=row.planStopId,
                    submitBy=row.submitBy,
                    caseId=row.caseId,
                    collectionType=row.collectionType,
                    photoStatus=row.photoStatus,
                    url=row.url,
                    submissionStatus=row.submissionStatus,
                    collectionStatus=row.collectionStatus,
                    submit_location=SubmitLocationSchema(
                        submitLatitude=row.submitLatitude,
                        submitLongitude=row.submitLongitude,
                        submitAccuracy=row.submitAccuracy,
                        submitTimestamp=row.submitTimestamp,
                    ),
                )
            )

        summary = VisitLogSummarySchema(
            total_submissions=len(rows),
            total_photos=photo_count,
            field_visit_count=field_visit_count,
            client_paid_count=client_paid_count,
            cash_collect_count=cash_collect_count,
            first_submission=rows[0].submitTimestamp if rows else None,
            last_submission=rows[-1].submitTimestamp if rows else None,
        )

        return items, summary