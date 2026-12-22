from sqlalchemy.ext.asyncio import AsyncSession
from datetime import time, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo
from sqlalchemy import select
import logging

from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.repositories.route_plan_repo.plan_stop_repository import PlanStopRepository
from app.services.tracking_route.route_helper import RouteHelper
from app.route_engines.find_route_service import OSRMService
from app.services.distance_service import DistanceService
from app.services.tracking_route.update_save import UpdateSave
from app.models.tracking import TrackingHistory
from app.core.constants import TrackingRouteStatus
from app.utils.datetime import get_myanmar_day_range
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)

logger = logging.getLogger(__name__)

class RouteService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.distance_service = DistanceService()
        self.tracking_repo = TrackingRepository(db)
        self.plan_stop_repo = PlanStopRepository(db)
        self.helper = RouteHelper(db)
        self.update_save = UpdateSave(db)

    # =========================================================
    # 1. UPDATE HISTORY DISTANCE_M
    # =========================================================

    # async def update_history_distances(
    #     self,
    #     points: list[TrackingHistory]
    # ) -> None:
    #     """
    #     Calculate Haversine distance for every point from
    #     its immediately previous point.
    #     First point of the day = 0 meters.
    #     """
    #     if not points:
    #         return

    #     previous_point = None
    #     now = datetime.now(TIMEZONE).replace(tzinfo=None)

    #     for point in points:
    #         if previous_point is None:
    #             point.distance_m = 0.0
    #         else:
    #             point.distance_m = self.distance_service.haversine_meters(
    #                 previous_point.trackingLatitude,
    #                 previous_point.trackingLongitude,
    #                 point.trackingLatitude,
    #                 point.trackingLongitude
    #             )

    #         point.updatedAt = now
    #         previous_point = point

    #     await self.db.flush()


    # async def generate_current_routes(
    #     self,
    #     personTracked: int,
    #     planDate: date,
    # ) -> dict[str, Any]:

    #     # -----------------------------------------------------
    #     # STEP 1: Get daily tracking history
    #     # -----------------------------------------------------

    #     points = await self.tracking_repo.get_histories_by_daily_route(
    #         personTracked,
    #         planDate,
    #     )

    #     if not points or len(points) < 2:
    #         return {
    #             "status": "skipped",
    #             "reason": "Insufficient tracking points",
    #             "personTracked": personTracked,
    #             "planDate": str(planDate),
    #         }

    #     points.sort(key=lambda p: p.dtTracked)

    #     # -----------------------------------------------------
    #     # STEP 2: Calculate tracking distances
    #     # -----------------------------------------------------

    #     # await self.update_history_distances(points)

    #     # -----------------------------------------------------
    #     # STEP 3: Get route plan
    #     # -----------------------------------------------------

    #     routePlanId = await self.plan_stop_repo.get_route_plan_id(
    #         personTracked,
    #         planDate,
    #     )

    #     # -----------------------------------------------------
    #     # STEP 4: Split continuous segments
    #     # -----------------------------------------------------

    #     segments = await self.helper.split_continuous_segments(points)

    #     # -----------------------------------------------------
    #     # STEP 5: Get existing CurrentRoute
    #     # -----------------------------------------------------

    #     existing_routes = await self.helper.get_existing_current_routes(
    #         personTracked,
    #         planDate,
    #     )

    #     existing_by_start_id = {
    #         route.startTrackingId: route
    #         for route in existing_routes
    #     }

    #     created_count = 0
    #     updated_count = 0
    #     skipped_count = 0

    #     processed_start_ids = set()

    #     # -----------------------------------------------------
    #     # STEP 6: Process changed segments only
    #     # -----------------------------------------------------

    #     for segment in segments:

    #         segment_points = segment["points"]

    #         start_tracking_id = segment_points[0].trackingId

    #         processed_start_ids.add(start_tracking_id)

    #         existing_route = existing_by_start_id.get(
    #             start_tracking_id
    #         )

    #         if not self.helper.is_route_changed(
    #             segment,
    #             existing_route,
    #         ):
    #             skipped_count += 1
    #             continue

    #         saved = await self.update_save.save_or_update_current_route(
    #             routePlanId=routePlanId,
    #             personTracked=personTracked,
    #             segment=segment,
    #             existing_route=existing_route,
    #         )

    #         if saved is None:
    #             continue

    #         route, coordinates, action = saved

    #         if action == "created":
    #             created_count += 1
    #         else:
    #             updated_count += 1

    #         # Ensure the route has a generated primary key.
    #         await self.db.flush()

    #         # -------------------------------------------------
    #         # STEP 7: Suspicious client detection
    #         # -------------------------------------------------

    #         await self.helper.detect_suspicious_for_updated_route(
    #             route=route,
    #             coordinates=coordinates,
    #             personTracked=personTracked,
    #             planDate=planDate,
    #         )

    #     # -----------------------------------------------------
    #     # STEP 7b: Process JUMP routes (normal -> last jump point)
    #     # -----------------------------------------------------
    #     jump_segments = await self.helper.extract_jump_segments(points)

    #     existing_jump_routes = await self.helper.get_existing_current_routes(
    #         personTracked,
    #         planDate,
    #         route_status=TrackingRouteStatus.JUMP.value,
    #     )

    #     existing_jump_by_start_id = {
    #         route.startTrackingId: route
    #         for route in existing_jump_routes
    #     }

    #     jump_created_count = 0
    #     jump_updated_count = 0
    #     jump_skipped_count = 0

    #     for jump_segment in jump_segments:
    #         start_tracking_id = jump_segment["previous_point"].trackingId
    #         existing_jump_route = existing_jump_by_start_id.get(start_tracking_id)

    #         if not self.helper.is_route_changed(jump_segment, existing_jump_route):
    #             jump_skipped_count += 1
    #             continue

    #         saved_jump = await self.update_save.save_or_update_jump_route(
    #             routePlanId=routePlanId,
    #             personTracked=personTracked,
    #             segment=jump_segment,
    #             existing_route=existing_jump_route,
    #         )

    #         if saved_jump is None:
    #             continue

    #         _, _, jump_action = saved_jump
    #         if jump_action == "created":
    #             jump_created_count += 1
    #         else:
    #             jump_updated_count += 1

    #     # -----------------------------------------------------
    #     # STEP 8: Update DailyRoute (CONTINUOUS & JUMP)
    #     # -----------------------------------------------------
    #     daily_route = await self.update_save.update_daily_route(
    #         personTracked=personTracked,
    #         planDate=planDate,
    #         route_status=TrackingRouteStatus.CONTINUOUS.value,
    #     )

    #     daily_jump_route = await self.update_save.update_daily_route(
    #         personTracked=personTracked,
    #         planDate=planDate,
    #         route_status=TrackingRouteStatus.JUMP.value,
    #     )

    #     await self.db.flush()

    #     # -----------------------------------------------------
    #     # STEP 9: Return summary
    #     # -----------------------------------------------------

    #     return {
    #         "status": "success",
    #         "personTracked": personTracked,
    #         "planDate": str(planDate),
    #         "routePlanId": routePlanId,

    #         "trackingPointCount": len(points),
    #         "segmentCount": len(segments),

    #         "createdCount": created_count,
    #         "updatedCount": updated_count,
    #         "skippedCount": skipped_count,

    #         "dailyRouteId": (
    #             daily_route.routeId if daily_route else None
    #         ),

    #         "dailyDistance_m": (
    #             daily_route.distance_m if daily_route else 0
    #         ),

    #         "jumpRouteId":(
    #             daily_jump_route.routeId if daily_jump_route else None
    #         ),

    #         "JumpRouteDistance_m": (
    #             daily_jump_route.distance_m if daily_jump_route else 0
    #         )
    #     }

    async def generate_current_routes(
        self,
        personTracked: int,
        planDate: date,
    ) -> dict[str, Any]:

        # -----------------------------------------------------
        # STEP 1: Get daily tracking history
        # -----------------------------------------------------
        points = await self.tracking_repo.get_histories_by_daily_route(
            personTracked,
            planDate,
        )

        if not points or len(points) < 2:
            return {
                "status": "skipped",
                "reason": "Insufficient tracking points",
                "personTracked": personTracked,
                "planDate": str(planDate),
            }

        points.sort(key=lambda p: p.dtTracked)

        # -----------------------------------------------------
        # STEP 2: Get route plan
        # -----------------------------------------------------
        routePlanId = await self.plan_stop_repo.get_route_plan_id(
            personTracked,
            planDate,
        )

        # -----------------------------------------------------
        # STEP 3: Split into CONTINUOUS & JUMP segments in one pass
        # -----------------------------------------------------
        all_segments = self.helper.split_segments_with_status(points)

        continuous_segments = [
            s for s in all_segments
            if s["status"] == TrackingRouteStatus.CONTINUOUS.value
        ]
        jump_segments = [
            s for s in all_segments
            if s["status"] == TrackingRouteStatus.JUMP.value
        ]

        # -----------------------------------------------------
        # STEP 4: Get existing CurrentRoute (CONTINUOUS & JUMP)
        # -----------------------------------------------------
        existing_routes = await self.helper.get_existing_current_routes(
            personTracked,
            planDate,
            route_status=TrackingRouteStatus.CONTINUOUS.value,
        )
        existing_by_start_id = {
            route.startTrackingId: route
            for route in existing_routes
        }

        existing_jump_routes = await self.helper.get_existing_current_routes(
            personTracked,
            planDate,
            route_status=TrackingRouteStatus.JUMP.value,
        )
        existing_jump_by_start_id = {
            route.startTrackingId: route
            for route in existing_jump_routes
        }

        created_count = 0
        updated_count = 0
        skipped_count = 0

        # -----------------------------------------------------
        # STEP 5: Process CONTINUOUS segments
        # -----------------------------------------------------
        for segment in continuous_segments:
            segment_points = segment["points"]
            start_tracking_id = segment_points[0].trackingId

            existing_route = existing_by_start_id.get(start_tracking_id)

            if not self.helper.is_route_changed(segment, existing_route):
                skipped_count += 1
                continue

            saved = await self.update_save.save_or_update_current_route(
                routePlanId=routePlanId,
                personTracked=personTracked,
                segment=segment,
                existing_route=existing_route,
            )

            if saved is None:
                continue

            route, coordinates, action = saved

            if action == "created":
                created_count += 1
            else:
                updated_count += 1

            await self.db.flush()

            # Suspicious client detection
            await self.helper.detect_suspicious_for_updated_route(
                route=route,
                coordinates=coordinates,
                personTracked=personTracked,
                planDate=planDate,
            )

        # -----------------------------------------------------
        # STEP 6: Process JUMP segments
        # -----------------------------------------------------
        jump_created_count = 0
        jump_updated_count = 0
        jump_skipped_count = 0

        for jump_segment in jump_segments:
            start_tracking_id = jump_segment["previous_point"].trackingId
            existing_jump_route = existing_jump_by_start_id.get(start_tracking_id)

            if not self.helper.is_route_changed(jump_segment, existing_jump_route):
                jump_skipped_count += 1
                continue

            saved_jump = await self.update_save.save_or_update_jump_route(
                routePlanId=routePlanId,
                personTracked=personTracked,
                segment=jump_segment,
                existing_route=existing_jump_route,
            )

            if saved_jump is None:
                continue

            _, _, jump_action = saved_jump
            if jump_action == "created":
                jump_created_count += 1
            else:
                jump_updated_count += 1

        # -----------------------------------------------------
        # STEP 7: Update DailyRoute (CONTINUOUS & JUMP)
        # -----------------------------------------------------
        daily_route = await self.update_save.update_daily_route(
            personTracked=personTracked,
            planDate=planDate,
            route_status=TrackingRouteStatus.CONTINUOUS.value,
        )

        daily_jump_route = await self.update_save.update_daily_route(
            personTracked=personTracked,
            planDate=planDate,
            route_status=TrackingRouteStatus.JUMP.value,
        )

        await self.db.flush()

        # -----------------------------------------------------
        # STEP 8: Return summary
        # -----------------------------------------------------
        return {
            "status": "success",
            "personTracked": personTracked,
            "planDate": str(planDate),
            "routePlanId": routePlanId,
            "trackingPointCount": len(points),
            "segmentCount": len(all_segments),
            "continuousSegmentCount": len(continuous_segments),
            "jumpSegmentCount": len(jump_segments),
            "createdCount": created_count,
            "updatedCount": updated_count,
            "skippedCount": skipped_count,
            "jumpCreatedCount": jump_created_count,
            "jumpUpdatedCount": jump_updated_count,
            "jumpSkippedCount": jump_skipped_count,
            "dailyRouteId": daily_route.routeId if daily_route else None,
            "dailyDistance_m": daily_route.distance_m if daily_route else 0,
            "jumpRouteId": daily_jump_route.routeId if daily_jump_route else None,
            "JumpRouteDistance_m": (
                daily_jump_route.distance_m if daily_jump_route else 0
            ),
        }


    async def generate_all_current_routes(
        self,
        planDate: date,
    ) -> dict[str, Any]:

        start_datetime, end_datetime = get_myanmar_day_range(planDate)
        
        stmt = (
            select(TrackingHistory.personTracked)
            .where(
                TrackingHistory.dtTracked >= start_datetime,
                TrackingHistory.dtTracked < end_datetime,
            )
            .distinct()
        )

        result = await self.db.execute(stmt)

        person_ids = result.scalars().all()

        results = []

        for person_id in person_ids:

            try:

                person_result = await self.generate_current_routes(
                    personTracked=person_id,
                    planDate=planDate,
                )

                await self.db.commit()

                results.append(person_result)

            except Exception as exc:

                await self.db.rollback()

                logger.exception(
                    "Route generation failed for personTracked=%s",
                    person_id,
                )

                results.append({
                    "status": "error",
                    "personTracked": person_id,
                    "planDate": str(planDate),
                    "message": str(exc),
                })

        return {
            "status": "completed",
            "planDate": str(planDate),
            "employeeCount": len(person_ids),
            "createdCount": sum(
                r.get("createdCount", 0) for r in results
            ),
            "updatedCount": sum(
                r.get("updatedCount", 0) for r in results
            ),
            "skippedCount": sum(
                r.get("skippedCount", 0) for r in results
            ),
            "errorCount": sum(
                1 for r in results if r["status"] == "error"
            ),
            "results": results,
        }