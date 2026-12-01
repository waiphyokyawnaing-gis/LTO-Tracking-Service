from typing import List, Dict, Any, Tuple
from .base import RouteFinder
from app.core.constants import TravelMode
from app.route_engines.travel_mode.foot import FootRouteFinder
from app.route_engines.ybs_route_service.ybs_route_service import find_ybs_routes
from app.config import settings


Coordinate = Tuple[float, float]


class BusWalkRouteFinder(RouteFinder):

    WALK_THRESHOLD_M = settings.WALK_THRESHOLD_M

    def __init__(self):
        self.foot_finder = FootRouteFinder()

    async def calculate_route(
        self,
        db,
        coordinates: List[Coordinate],
        optimize: bool = False,
    ) -> Dict[str, Any]:

        if len(coordinates) != 2:
            raise ValueError(
                "BusWalkRouteFinder requires "
                "exactly two coordinates"
            )

        origin = coordinates[0]
        destination = coordinates[1]

        # =====================================================
        # 1. Calculate actual walking route
        # =====================================================

        foot_result = await self.foot_finder.calculate_route(
            coordinates=[
                origin,
                destination
            ],
            optimize=False,
        )

        walking_distance_m = sum(
            segment["distance_m"]
            for segment in foot_result["segments"]
        )

        walking_duration_sec = sum(
            segment["duration_sec"]
            for segment in foot_result["segments"]
        )

        # =====================================================
        # 2. If <= 1 km → WALK
        # =====================================================

        if walking_distance_m <= self.WALK_THRESHOLD_M:

            return {
                "optimized_indices": [0, 1],

                "segments": [
                    {
                        "sequence_no": 1,

                        "distance_m":
                            walking_distance_m,

                        "duration_sec":
                            walking_duration_sec,

                        "travel_mode":
                            TravelMode.FOOT.value,

                        "geom_wkt":
                            self._merge_foot_geometry(
                                foot_result
                            ),
                    }
                ]
            }

        # =====================================================
        # 3. > 1 km → Find YBS route
        # =====================================================

        ybs_route = find_ybs_routes(
            db=db,
            origin={
                "lng": origin[0],
                "lat": origin[1],
            },
            destination={
                "lng": destination[0],
                "lat": destination[1],
            },
        )

        # =====================================================
        # 4. No YBS route → fallback WALK
        # =====================================================

        if not ybs_route:

            return {
                "optimized_indices": [0, 1],

                "segments": [
                    {
                        "sequence_no": 1,

                        "distance_m":
                            walking_distance_m,

                        "duration_sec":
                            walking_duration_sec,

                        "travel_mode":
                            TravelMode.FOOT.value,

                        "geom_wkt":
                            self._merge_foot_geometry(
                                foot_result
                            ),
                    }
                ]
            }

        # =====================================================
        # 5. Select best YBS route
        # =====================================================

        # best_ybs_route = min(
        #     ybs_routes,
        #     key=lambda route:
        #         route.get(
        #             "total_duration_sec",
        #             float("inf")
        #         )
        # )

        # =====================================================
        # 6. Create ONE BUS_WALKING segment
        # =====================================================

        segment = {
            "sequence_no": 1,

            "distance_m": float(
                ybs_route.get(
                    "total_distance_m",
                    0.0
                )
            ),

            "duration_sec": int(
                ybs_route.get(
                    "total_duration_sec",
                    0
                )
            ),

            "travel_mode":
                TravelMode.BUS_WALKING.value,

            "geom_wkt":
                self._geometry_to_wkt(
                    ybs_route.get("geometry")
                ),

            "detail":
                ybs_route,
        }

        return {
            "optimized_indices": [0, 1],

            "segments": [
                segment
            ]
        }

    # =========================================================
    # Foot geometry
    # =========================================================

    def _merge_foot_geometry(
        self,
        foot_result: Dict[str, Any]
    ) -> str:

        geometries = []

        for segment in foot_result.get(
            "segments",
            []
        ):

            geom = segment.get(
                "geom_wkt"
            )

            if geom:
                geometries.append(geom)

        if not geometries:
            return "SRID=4326;LINESTRING EMPTY"

        # For two-point foot route there should normally
        # only be one geometry.
        if len(geometries) == 1:
            return geometries[0]

        return self._merge_wkt_lines(
            geometries
        )

    # =========================================================
    # Convert YBS geometry → WKT
    # =========================================================

    def _geometry_to_wkt(
        self,
        geometry: Dict[str, Any] | None,
    ) -> str:

        if not geometry:
            return (
                "SRID=4326;"
                "GEOMETRYCOLLECTION EMPTY"
            )

        geometry_type = geometry.get(
            "type"
        )

        coordinates = geometry.get(
            "coordinates"
        )

        if not coordinates:
            return (
                "SRID=4326;"
                "GEOMETRYCOLLECTION EMPTY"
            )

        # -----------------------------------------------------
        # MultiLineString
        # -----------------------------------------------------

        if geometry_type == "MultiLineString":

            lines = []

            for line in coordinates:

                points = ", ".join(
                    f"{point[0]} {point[1]}"
                    for point in line
                )

                if points:
                    lines.append(
                        f"({points})"
                    )

            if not lines:
                return (
                    "SRID=4326;"
                    "MULTILINESTRING EMPTY"
                )

            return (
                "SRID=4326;"
                "MULTILINESTRING("
                + ", ".join(lines)
                + ")"
            )

        # -----------------------------------------------------
        # LineString
        # -----------------------------------------------------

        if geometry_type == "LineString":

            points = ", ".join(
                f"{point[0]} {point[1]}"
                for point in coordinates
            )

            return (
                "SRID=4326;"
                f"LINESTRING({points})"
            )

        raise ValueError(
            f"Unsupported geometry type: "
            f"{geometry_type}"
        )

    # =========================================================
    # Merge WKT LineStrings
    # =========================================================

    def _merge_wkt_lines(
        self,
        geometries: List[str]
    ) -> str:

        # This is only a fallback for multiple
        # foot segments.
        #
        # If you already have a geometry utility
        # using shapely/linemerge, use that instead.

        if not geometries:
            return "SRID=4326;LINESTRING EMPTY"

        return geometries[0]