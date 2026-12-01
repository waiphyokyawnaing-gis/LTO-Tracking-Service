from typing import Any, Dict, List, Tuple
from app.core.constants import TravelMode
from app.route_engines.osrm_services import OSRMService_TravelMode
from app.route_engines.travel_mode.optimizer import RouteOptimizer
from .base import RouteFinder

Coordinate = Tuple[float, float]

class BicycleRouteFinder(RouteFinder):

    def __init__(self):
            self.client = OSRMService_TravelMode(
                travel_mode=TravelMode.BICYCLE
            )
            self.optimizer = RouteOptimizer()

    # =========================================================
    # Coordinate Normalizer
    # =========================================================

    @staticmethod
    def _normalize_coordinates(
        coordinates: List[Any],
    ) -> List[Coordinate]:

        normalized = []

        for point in coordinates:

            # ---------------------------------------------
            # Dict
            # {"lat": 16.77, "lng": 96.13}
            # ---------------------------------------------

            if isinstance(point, dict):

                try:
                    lon = float(point["lng"])
                    lat = float(point["lat"])

                except KeyError as e:
                    raise ValueError(
                        f"Coordinate dict missing key: {e}"
                    )

            # ---------------------------------------------
            # Tuple / List
            # (96.13, 16.77)
            # [96.13, 16.77]
            # ---------------------------------------------

            elif isinstance(point, (tuple, list)):

                if len(point) != 2:
                    raise ValueError(
                        "Coordinate must contain "
                        "(longitude, latitude)"
                    )

                lon = float(point[0])
                lat = float(point[1])

            else:

                raise TypeError(
                    "Coordinate must be either "
                    "dict {'lat', 'lng'} or "
                    "tuple/list (lng, lat)"
                )

            normalized.append(
                (lon, lat)
            )

        return normalized

    # =========================================================
    # Convert OSRM leg geometry -> WKT
    # =========================================================

    def _convert_leg_to_wkt(
        self,
        leg: Dict[str, Any],
    ) -> str:

        coords = []

        for step in leg.get("steps", []):

            geometry = step.get(
                "geometry",
                {}
            )

            for coord in geometry.get(
                "coordinates",
                []
            ):

                if (
                    not coords
                    or coords[-1] != coord
                ):
                    coords.append(coord)

        if not coords:
            return (
                "SRID=4326;"
                "LINESTRING EMPTY"
            )

        points_str = ", ".join(
            f"{c[0]} {c[1]}"
            for c in coords
        )

        return (
            "SRID=4326;"
            f"LINESTRING({points_str})"
        )

    # =========================================================
    # Calculate Route
    # =========================================================

    async def calculate_route(
        self,
        coordinates: List[Any],
        optimize: bool = False,
    ) -> Dict[str, Any]:

        if len(coordinates) < 2:

            raise ValueError(
                "At least two coordinates are required"
            )

        # =====================================================
        # 1. Normalize coordinates
        # =====================================================

        route_coordinates = (
            self._normalize_coordinates(
                coordinates
            )
        )

        # Keep original ordering

        original_indices = list(
            range(len(route_coordinates))
        )

        ordered_indices = (
            original_indices.copy()
        )

        # =====================================================
        # 2. Optimize
        # =====================================================

        if (
            optimize
            and len(route_coordinates) > 2
        ):

            matrix = await self.client.get_table(
                route_coordinates
            )

            ordered_indices = (
                self.optimizer.optimize_route(matrix)
            )

        # =====================================================
        # 3. Reorder coordinates
        # =====================================================

        ordered_coordinates = [
            route_coordinates[index]
            for index in ordered_indices
        ]

        # =====================================================
        # 4. Call OSRM
        # =====================================================

        osrm_data = await self.client.get_route(
            ordered_coordinates
        )

        routes = osrm_data.get(
            "routes",
            []
        )

        if not routes:

            raise RuntimeError(
                "OSRM returned no route"
            )

        route = routes[0]

        legs = route.get(
            "legs",
            []
        )

        if not legs:

            raise RuntimeError(
                "OSRM returned no route legs"
            )

        # =====================================================
        # 5. Build segments
        # =====================================================

        segments = []

        for index, leg in enumerate(
            legs,
            start=1
        ):

            segments.append(
                {
                    "sequence_no": index,

                    "distance_m": float(
                        leg.get(
                            "distance",
                            0.0
                        )
                    ),

                    "duration_sec": int(
                        leg.get(
                            "duration",
                            0
                        )
                    ),

                    "travel_mode":
                        TravelMode.BICYCLE.value,

                    "geom_wkt":
                        self._convert_leg_to_wkt(
                            leg
                        ),
                }
            )

        # =====================================================
        # 6. Totals
        # =====================================================

        total_distance_m = sum(
            segment["distance_m"]
            for segment in segments
        )

        total_travel_duration_sec = sum(
            segment["duration_sec"]
            for segment in segments
        )

        # =====================================================
        # 7. Return
        # =====================================================

        return {

            "optimized_indices":
                ordered_indices,

            "sequence_changed":
                ordered_indices
                != original_indices,

            "total_distance_m":
                total_distance_m,

            "total_travel_duration_sec":
                total_travel_duration_sec,

            "segments":
                segments,
        }