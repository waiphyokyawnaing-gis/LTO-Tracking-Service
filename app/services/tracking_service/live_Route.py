from datetime import date
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.route_repo.route_repo import RouteRepository
from app.repositories.tracking_repo.tracking_repository import TrackingRepository
from app.schemas.tracking import HistoryPointResponse
from app.schemas.live_route import LiveRouteResponse, UpdatedRouteResponse, OSRMCoordinate

class OsrmRouteServiceProtocol(Protocol):
    async def get_route(
        self,
        coordinates: list[tuple[float, float]],
    ) -> dict | None:
        ...
        
class LiveRouteService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.tracking_repo = TrackingRepository(db)
        self.route_repo = RouteRepository(db)

    async def get_live_route(
        self,
        personTracked: int,
        target_date: date,
    ) -> LiveRouteResponse:
        # 1. Fetch and format tracking history points
        tracking_points = await self.tracking_repo.get_histories_by_daily_route(
            personTracked=personTracked,
            target_date=target_date,
        )

        formatted_points = [
            HistoryPointResponse(
                trackingLatitude=point.trackingLatitude,
                trackingLongitude=point.trackingLongitude,
                trackingAccuracy=point.trackingAccuracy,
                calculated_speed_kmh=getattr(point, "calculated_speed_kmh", None),
                movement_status=getattr(point, "movement_status", None),
                trackingHeading=point.trackingHeading,
                batteryPercentage=point.batteryPercentage,
                dtTracked=point.dtTracked,
            )
            for point in tracking_points
        ]

        # 2. Fetch daily routes and map the selected route to the response schema
        existing_routes = await self.route_repo.get_daily_routes_for_live_route(
            person_tracked=personTracked,
            replay_date=target_date,
        )

        if not existing_routes:
            current_route = UpdatedRouteResponse(
                personTracked=personTracked,
                planDate=target_date,
            )
        else:
            route = existing_routes[0]
            current_route = UpdatedRouteResponse(
                personTracked=personTracked,
                planDate=target_date,
                routePlanId=route.routePlanId,
                startTime=route.startTime,
                endTime=route.endTime,
                total_distance_m=route.distance_m or 0.0,
                actual_moving_time_sec=route.actual_moving_time_sec or 0.0,
                average_speed_kmh=route.average_speed_kmh,
                trackingPointCount=route.trackingPointCount or 0,
                route_geom=route.route_geom,
            )

        return LiveRouteResponse(
            Route=current_route,
            tracking_points=formatted_points,
        )

    # =========================================================
    # GET LIVE ROUTE
    # =========================================================
    
    async def get_live_route_with_osrm(
        self,
        personTracked: int,
        target_date: date,
    ) -> LiveRouteResponse:

        # -----------------------------------------------------
        # STEP 1: FETCH TRACKING HISTORY
        # -----------------------------------------------------

        tracking_points = (
            await self.tracking_repo.get_histories_by_daily_route(
                personTracked=personTracked,
                target_date=target_date,
            )
        )

        # -----------------------------------------------------
        # STEP 2: PREPARE OSRM COORDINATES
        # -----------------------------------------------------

        osrm_coordinates: list[OSRMCoordinate] = []

        for point in tracking_points:

            # Validate coordinates
            if (
                point.trackingLatitude is None
                or point.trackingLongitude is None
            ):
                continue

            latitude = float(point.trackingLatitude)
            longitude = float(point.trackingLongitude)

            # Validate geographic coordinate ranges
            if not (-90 <= latitude <= 90):
                continue

            if not (-180 <= longitude <= 180):
                continue

            # OSRM requires (longitude, latitude)
            coordinate: OSRMCoordinate = (
                longitude,
                latitude,
            )

            # Avoid consecutive duplicate coordinates
            if (
                not osrm_coordinates
                or osrm_coordinates[-1] != coordinate
            ):
                osrm_coordinates.append(coordinate)

        # -----------------------------------------------------
        # STEP 3: FETCH DAILY ROUTES
        # -----------------------------------------------------

        existing_routes = (
            await self.route_repo.get_daily_routes_for_live_route(
                person_tracked=personTracked,
                replay_date=target_date,
            )
        )

        # -----------------------------------------------------
        # STEP 4: FORMAT DAILY ROUTE
        # -----------------------------------------------------

        if not existing_routes:

            current_route = UpdatedRouteResponse(
                personTracked=personTracked,
                planDate=target_date,
            )

        else:

            route = existing_routes[0]

            current_route = UpdatedRouteResponse(
                personTracked=personTracked,
                planDate=target_date,

                routePlanId=route.routePlanId,

                startTime=route.startTime,
                endTime=route.endTime,

                total_distance_m=route.distance_m or 0.0,

                actual_moving_time_sec=(
                    route.actual_moving_time_sec or 0.0
                ),

                average_speed_kmh=route.average_speed_kmh,

                trackingPointCount=(
                    route.trackingPointCount or 0
                ),

                # Repository converts WKBElement to GeoJSON
                route_geom=getattr(
                    route,
                    "route_geom_geojson",
                    None,
                ),
            )

        # -----------------------------------------------------
        # STEP 5: RETURN RESPONSE
        # -----------------------------------------------------

        return LiveRouteResponse(
            Route=current_route,
            osrm_coordinates=osrm_coordinates,
        )


    async def get_live_routes_for_employees(
        self,
        person_tracked_ids: list[int],
        target_date: date,
    ) -> list[LiveRouteResponse]:
        responses: list[LiveRouteResponse] = []

        for person_tracked in person_tracked_ids:
            tracking_points = await self.tracking_repo.get_histories_by_daily_route(
                personTracked=person_tracked,
                target_date=target_date,
            )

            formatted_points = [
                HistoryPointResponse(
                    trackingLatitude=point.trackingLatitude,
                    trackingLongitude=point.trackingLongitude,
                    trackingAccuracy=point.trackingAccuracy,
                    calculated_speed_kmh=getattr(point, "calculated_speed_kmh", None),
                    movement_status=getattr(point, "movement_status", None),
                    trackingHeading=point.trackingHeading,
                    batteryPercentage=point.batteryPercentage,
                    dtTracked=point.dtTracked,
                )
                for point in tracking_points
            ]

            existing_routes = await self.route_repo.get_daily_routes_for_live_route(
                person_tracked=person_tracked,
                replay_date=target_date,
            )

            if not existing_routes:
                current_route = UpdatedRouteResponse(
                    personTracked=person_tracked,
                    planDate=target_date,
                )
            else:
                route = existing_routes[0]
                current_route = UpdatedRouteResponse(
                    personTracked=person_tracked,
                    planDate=target_date,
                    routePlanId=route.routePlanId,
                    startTime=route.startTime,
                    endTime=route.endTime,
                    total_distance_m=route.distance_m or 0.0,
                    actual_moving_time_sec=route.actual_moving_time_sec or 0.0,
                    average_speed_kmh=route.average_speed_kmh,
                    trackingPointCount=route.trackingPointCount or 0,
                    route_geom=route.route_geom,
                )

            responses.append(
                LiveRouteResponse(
                    Route=current_route,
                    tracking_points=formatted_points,
                )
            )

        return responses
    
    async def get_live_routes_for_employees_with_osrm(
        self,
        person_tracked_ids: list[int],
        target_date: date,
    ) -> list[LiveRouteResponse]:

        responses: list[LiveRouteResponse] = []

        # -----------------------------------------------------
        # PROCESS EACH EMPLOYEE
        # -----------------------------------------------------

        for person_tracked in person_tracked_ids:

            # -------------------------------------------------
            # STEP 1: FETCH TRACKING HISTORY
            # -------------------------------------------------

            tracking_points = (
                await self.tracking_repo.get_histories_by_daily_route(
                    personTracked=person_tracked,
                    target_date=target_date,
                )
            )

            # -------------------------------------------------
            # STEP 2: PREPARE OSRM COORDINATES
            # -------------------------------------------------

            osrm_coordinates: list[OSRMCoordinate] = []

            for point in tracking_points:

                if (
                    point.trackingLatitude is None
                    or point.trackingLongitude is None
                ):
                    continue

                latitude = float(point.trackingLatitude)
                longitude = float(point.trackingLongitude)

                # Validate coordinate ranges
                if not (-90 <= latitude <= 90):
                    continue

                if not (-180 <= longitude <= 180):
                    continue

                # OSRM coordinate format:
                # (longitude, latitude)

                coordinate: OSRMCoordinate = (
                    longitude,
                    latitude,
                )

                # Remove consecutive duplicate coordinates
                if (
                    not osrm_coordinates
                    or osrm_coordinates[-1] != coordinate
                ):
                    osrm_coordinates.append(coordinate)

            # -------------------------------------------------
            # STEP 3: FETCH DAILY ROUTES
            # -------------------------------------------------

            existing_routes = (
                await self.route_repo.get_daily_routes_for_live_route(
                    person_tracked=person_tracked,
                    replay_date=target_date,
                )
            )

            # -------------------------------------------------
            # STEP 4: FORMAT DAILY ROUTE
            # -------------------------------------------------

            if not existing_routes:

                current_route = UpdatedRouteResponse(
                    personTracked=person_tracked,
                    planDate=target_date,
                )

            else:

                route = existing_routes[0]

                current_route = UpdatedRouteResponse(
                    personTracked=person_tracked,
                    planDate=target_date,

                    routePlanId=route.routePlanId,

                    startTime=route.startTime,
                    endTime=route.endTime,

                    total_distance_m=route.distance_m or 0.0,

                    actual_moving_time_sec=(
                        route.actual_moving_time_sec or 0.0
                    ),

                    average_speed_kmh=route.average_speed_kmh,

                    trackingPointCount=(
                        route.trackingPointCount or 0
                    ),

                    route_geom=getattr(
                        route,
                        "route_geom_geojson",
                        None,
                    ),
                )

            # -------------------------------------------------
            # STEP 5: APPEND EMPLOYEE RESPONSE
            # -------------------------------------------------

            responses.append(
                LiveRouteResponse(
                    Route=current_route,
                    osrm_coordinates=osrm_coordinates,
                )
            )

        # -----------------------------------------------------
        # STEP 6: RETURN ALL EMPLOYEE ROUTES
        # -----------------------------------------------------

        return responses
