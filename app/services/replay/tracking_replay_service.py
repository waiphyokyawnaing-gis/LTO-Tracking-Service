
from datetime import date, datetime, time, timedelta

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from geoalchemy2.shape import to_shape

from app.models.tracking import TrackingHistory
from app.models.tracking_route import DailyRoute

from app.services.replay.route_interpolation_service import (
    RouteInterpolationService
)
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.repositories.route_repo.route_repo import RouteRepository
from app.services.tracking_route.constant import JUMP_STATUSES


class TrackingReplayService:

    def __init__(self, db: AsyncSession):

        self.db = db

        self.interpolator = RouteInterpolationService(
            snap_tolerance_m=50
        )
        self.tracking_repo = TrackingRepository(db)
        self.route_repo = RouteRepository(db)

    
    # --------------------------------------------------
    # STEP 1: SERIALIZE ACTUAL GPS POINT
    # --------------------------------------------------

    @staticmethod
    def serialize_actual_point(record):

        status = (
            record.movement_status or ""
        ).upper()

        return {

            "trackingId": record.trackingId,

            "latitude": record.trackingLatitude,

            "longitude": record.trackingLongitude,

            "dtTracked": record.dtTracked,

            # Original TrackingHistory value.
            "trackingType": record.trackingPointType,

            "pointSource": "ACTUAL",

            "isInterpolated": False,

            "movementStatus": status,

            "movementConfidence": (
                record.movement_confidence
            ),

            "trackingAccuracy": (
                record.trackingAccuracy
            ),

            "trackingSpeed": (
                record.trackingSpeed
            ),

            "trackingHeading": (
                record.trackingHeading
            ),

            "interpolation": None
        }

    # --------------------------------------------------
    # STEP 2: GENERATE REPLAY
    # --------------------------------------------------

    async def generate_replay(
        self,
        person_tracked: int,
        replay_date: date,
        interval_seconds: int = 10,
        max_gap_seconds: int = 300
    ):

        if interval_seconds < 1:
            raise ValueError(
                "interval_seconds must be greater than zero"
            )

        if max_gap_seconds < 1:
            raise ValueError(
                "max_gap_seconds must be greater than zero"
            )

        records = await self.tracking_repo.get_daily_tracking_history(
            personTracked=person_tracked,
            planDate=replay_date
        )

        if not records:

            return {
                "personTracked": person_tracked,
                "date": replay_date,
                "summary": {},
                "replay": {
                    "points": []
                },
                "gaps": []
            }

        routes = await self.route_repo.get_daily_routes_from_daily_route(
            person_tracked,
            replay_date
        )

        # ----------------------------------------------
        # STEP 5.1: Separate JUMP records
        # ----------------------------------------------

        normal_records = []
        jump_records = []

        for record in records:

            status = (
                record.movement_status or ""
            ).upper()

            if status in JUMP_STATUSES:

                jump_records.append(record)

            else:

                normal_records.append(record)

        # ----------------------------------------------
        # STEP 5.2: Add actual normal points
        # ----------------------------------------------

        replay_points = []

        for record in normal_records:

            replay_points.append(
                self.serialize_actual_point(record)
            )

        gaps = []

        interpolated_count = 0

        # ----------------------------------------------
        # STEP 5.3: Generate virtual points
        # ----------------------------------------------

        for index in range(
            len(normal_records) - 1
        ):

            start_record = normal_records[index]

            end_record = normal_records[index + 1]

            gap_seconds = (
                end_record.dtTracked
                - start_record.dtTracked
            ).total_seconds()

            if gap_seconds <= 0:
                continue

            if gap_seconds > max_gap_seconds:

                gaps.append({

                    "fromTrackingId": (
                        start_record.trackingId
                    ),

                    "toTrackingId": (
                        end_record.trackingId
                    ),

                    "durationSeconds": gap_seconds,

                    "reason": "MAX_GAP_EXCEEDED"
                })

                continue

            # Find DailyRoute containing both GPS records.
            daily_route = self.route_repo.find_matching_route(
                routes,
                start_record,
                end_record
            )

            if daily_route is None:

                gaps.append({

                    "fromTrackingId": (
                        start_record.trackingId
                    ),

                    "toTrackingId": (
                        end_record.trackingId
                    ),

                    "durationSeconds": gap_seconds,

                    "reason": "DAILY_ROUTE_NOT_FOUND"
                })

                continue

            if daily_route.route_geom is None:

                gaps.append({

                    "fromTrackingId": (
                        start_record.trackingId
                    ),

                    "toTrackingId": (
                        end_record.trackingId
                    ),

                    "reason": "EMPTY_ROUTE_GEOMETRY"
                })

                continue

            route_geometry = to_shape(
                daily_route.route_geom
            )

            # Extract the matching road segment.
            route_segment = (
                self.interpolator.extract_segment(

                    route_geometry=route_geometry,

                    start_lon=start_record.trackingLongitude,

                    start_lat=start_record.trackingLatitude,

                    end_lon=end_record.trackingLongitude,

                    end_lat=end_record.trackingLatitude
                )
            )

            if route_segment is None:

                gaps.append({

                    "fromTrackingId": (
                        start_record.trackingId
                    ),

                    "toTrackingId": (
                        end_record.trackingId
                    ),

                    "durationSeconds": gap_seconds,

                    "reason": "ROUTE_SEGMENT_NOT_FOUND"
                })

                continue

            # Generate virtual points.
            virtual_points = (
                self.interpolator.generate_points(

                    route_segment=route_segment,

                    start_record=start_record,

                    end_record=end_record,

                    interval_seconds=interval_seconds
                )
            )

            replay_points.extend(
                virtual_points
            )

            interpolated_count += len(
                virtual_points
            )

        # ----------------------------------------------
        # STEP 5.4: Restore skipped JUMP points
        # ----------------------------------------------

        for record in jump_records:

            replay_points.append(
                self.serialize_actual_point(record)
            )

        # ----------------------------------------------
        # STEP 5.5: Sort all points by dtTracked
        # ----------------------------------------------

        replay_points.sort(
            key=lambda point: (

                point["dtTracked"],

                # Actual GPS point before virtual point
                # when timestamps are identical.
                0 if not point["isInterpolated"] else 1,

                point["trackingId"] or 0
            )
        )

        for sequence, point in enumerate(
            replay_points,
            start=1
        ):

            point["sequence"] = sequence

        # ----------------------------------------------
        # STEP 5.6: Summary
        # ----------------------------------------------

        return {

            "personTracked": person_tracked,

            "date": replay_date,

            "summary": {

                "totalActualPoints": len(records),

                "totalNormalPoints": len(
                    normal_records
                ),

                "totalJumpPoints": len(
                    jump_records
                ),

                "totalInterpolatedPoints": (
                    interpolated_count
                ),

                "totalReplayPoints": len(
                    replay_points
                ),

                "totalGaps": len(gaps),

                "totalDailyRoutes": len(routes)
            },

            "replay": {

                "startTime": records[0].dtTracked,

                "endTime": records[-1].dtTracked,

                "intervalSeconds": interval_seconds,

                "points": replay_points
            },

            "gaps": gaps
        }
