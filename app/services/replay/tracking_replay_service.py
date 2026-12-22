from datetime import date

from geoalchemy2.shape import to_shape
from shapely.geometry import LineString
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.route_repo.route_repo import RouteRepository
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.services.replay.route_interpolation_service import RouteInterpolationService
from app.services.tracking_route.constant import JUMP_STATUSES


class TrackingReplayService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.interpolator = RouteInterpolationService(snap_tolerance_m=50)
        self.tracking_repo = TrackingRepository(db)
        self.route_repo = RouteRepository(db)

    @staticmethod
    def serialize_actual_point(record):
        status = (record.movement_status or "").upper()
        return {
            "trackingId": getattr(record, "trackingId", None),
            "latitude": record.trackingLatitude,
            "longitude": record.trackingLongitude,
            "dtTracked": record.dtTracked,
            "trackingType": record.trackingPointType,
            "pointSource": "ACTUAL",
            "isInterpolated": False,
            "movementStatus": status,
            "movementConfidence": record.movement_confidence,
            "trackingAccuracy": record.trackingAccuracy,
            "trackingSpeed": record.trackingSpeed,
            "trackingHeading": record.trackingHeading,
            "interpolation": None,
        }

    async def generate_replay(
        self,
        person_tracked: int,
        replay_date: date,
        interval_seconds: int = 10,
    ):
        if interval_seconds < 1:
            raise ValueError("interval_seconds must be greater than zero")

        records = await self.tracking_repo.get_daily_tracking_history(
            personTracked=person_tracked,
            planDate=replay_date,
        )

        if not records:
            return {
                "personTracked": person_tracked,
                "date": replay_date,
                "summary": {},
                "replay": {"points": []},
                "gaps": [],
            }

        records = sorted(records, key=lambda r: r.dtTracked)
        routes = await self.route_repo.get_daily_routes_from_daily_route(
            person_tracked,
            replay_date,
        )

        # 1.  Remove GPS Jump point 
        valid_records = [
            r for r in records
            if (r.movement_status or "").upper() not in JUMP_STATUSES
        ]

        jump_count = len(records) - len(valid_records)

        if len(valid_records) < 2:
            valid_records = records

        replay_points = [self.serialize_actual_point(record) for record in valid_records]
        interpolated_count = 0

        # 2. Reduce gap 
        for index in range(len(valid_records) - 1):
            start_record = valid_records[index]
            end_record = valid_records[index + 1]

            gap_seconds = (end_record.dtTracked - start_record.dtTracked).total_seconds()
            if gap_seconds <= interval_seconds:
                continue

            route_segment = None
            method = "DAILY_ROUTE_GEOMETRY"
            replay_type = "INTERPOLATED"
            confidence = "HIGH"

            # 2a. Daily route geometry ရှိရင် အရင်ရှာမယ်
            daily_route = self.route_repo.find_matching_route(
                routes, start_record, end_record
            )
            if daily_route is not None and daily_route.route_geom is not None:
                route_geometry = to_shape(daily_route.route_geom)
                route_segment = self.interpolator.extract_segment(
                    route_geometry=route_geometry,
                    start_lon=start_record.trackingLongitude,
                    start_lat=start_record.trackingLatitude,
                    end_lon=end_record.trackingLongitude,
                    end_lat=end_record.trackingLatitude,
                )

            # 2b. Route မရှိရင် / snap မမိရင် Fallback မျဉ်းဖြောင့်နဲ့ တွက်မယ်
            if route_segment is None:
                route_segment = LineString([
                    (start_record.trackingLongitude, start_record.trackingLatitude),
                    (end_record.trackingLongitude, end_record.trackingLatitude),
                ])
                method = "LINEAR_FALLBACK"
                replay_type = "FALLBACK_INTERPOLATED"
                confidence = "LOW"

            virtual_points = self.interpolator.generate_points(
                route_segment=route_segment,
                start_record=start_record,
                end_record=end_record,
                interval_seconds=interval_seconds,
                replay_type=replay_type,
                route_confidence=confidence,
                method=method,
            )

            if virtual_points:
                replay_points.extend(virtual_points)
                interpolated_count += len(virtual_points)

        # 3. အချိန်အလိုက် ပြန်စီမယ်
        replay_points.sort(
            key=lambda point: (
                point["dtTracked"],
                1 if point["isInterpolated"] else 0,
                point["trackingId"] or 0,
            )
        )

        for sequence, point in enumerate(replay_points, start=1):
            point["sequence"] = sequence

        return {
            "personTracked": person_tracked,
            "date": replay_date,
            "summary": {
                "totalActualPoints": len(records),
                "totalNormalPoints": len(valid_records),
                "totalJumpPointsRemoved": jump_count,
                "totalInterpolatedPoints": interpolated_count,
                "totalReplayPoints": len(replay_points),
                "totalGaps": 0,
                "totalDailyRoutes": len(routes),
            },
            "replay": {
                "startTime": valid_records[0].dtTracked,
                "endTime": valid_records[-1].dtTracked,
                "intervalSeconds": interval_seconds,
                "points": replay_points,
            },
            "gaps": [],
        }