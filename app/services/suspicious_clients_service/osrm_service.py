import math
import httpx
from app.config import settings
from app.core.constants import TravelMode
import logging
from typing import Any

logger = logging.getLogger(__name__)



class OsrmService:
    def __init__(self):
        pass


    # =========================================================
    # 1. TRAVEL MODE -> SPEED (m/s) & OSRM ENDPOINT
    # =========================================================
    def _resolve_travel_profile(self, raw_mode: str | None) -> tuple[str, float, str, str]:
            """
            Returns: (normalized_code, speed_m_per_sec, osrm_base_url, osrm_profile)
            """
            mode = (raw_mode or "WLK").strip().upper()
    
            if mode in {TravelMode.CAR, TravelMode.MOTORCYCLE}:
                return mode, 8.33, settings.OSRM_CAR_URL.rstrip("/"), "driving"   # ~30 km/h
            if mode in {TravelMode.BICYCLE}:
                return mode, 4.17, settings.OSRM_BICYCLE_URL.rstrip("/"), "bike"  # ~15 km/h
    
            # Default: Walking / Foot (WLK, FOT, etc.)
            return mode, 1.39, settings.OSRM_FOOT_URL.rstrip("/"), "foot"        # ~5 km/h
    
    @staticmethod
    def _haversine_meters(
        lon1: float,
        lat1: float,
        lon2: float,
        lat2: float,
    ) -> float:
        """Calculate straight-line distance between two WGS84 coordinates."""

        earth_radius_m = 6_371_000.0

        lat1_rad = math.radians(lat1)
        lat2_rad = math.radians(lat2)

        delta_lat = math.radians(lat2 - lat1)
        delta_lon = math.radians(lon2 - lon1)

        a = (
            math.sin(delta_lat / 2) ** 2
            + math.cos(lat1_rad)
            * math.cos(lat2_rad)
            * math.sin(delta_lon / 2) ** 2
        )

        return 2 * earth_radius_m * math.asin(
            min(1.0, math.sqrt(a))
        )

    @staticmethod
    def _is_valid_coordinate(
            longitude: float,
            latitude: float,
        ) -> bool:
            return (
                math.isfinite(longitude)
                and math.isfinite(latitude)
                and -180 <= longitude <= 180
                and -90 <= latitude <= 90
            )
    
    # =========================================================
    # 2. OSRM ROAD DISTANCE & DURATION
    # ========================================================= 
    async def _get_osrm_table_distance_duration(
            self,
            candidate_cases: dict[int, tuple],
            osrm_base_url: str,
            osrm_profile: str,
            fallback_speed_mps: float,
            batch_size: int = 50,
        ) -> dict[int, tuple[float, float]]:
            """
            Calculate road distance and duration for candidate-specific
            origin/destination pairs using the OSRM Table API.
    
            Each candidate uses:
                origin      = nearest point on the tracking feature
                destination = candidate client's home location
    
            For POINT features, all origins are normally identical. The method
            sends one source and multiple destinations.
    
            For LINESTRING features, each candidate can have a different nearest
            point. The method sends paired sources and destinations, requests a
            source-to-destination matrix, and extracts its diagonal. This
            preserves the same origin/destination pair that the previous
            individual Route API calls used.
    
            Returns:
                {
                    case_id: (road_distance_m, road_duration_sec),
                    ...
                }
    
            If OSRM returns null/unreachable results or a request fails, the
            corresponding candidate receives a Haversine estimate.
            """
    
            results: dict[int, tuple[float, float]] = {}
    
            if not candidate_cases:
                return results
    
            if batch_size < 1:
                raise ValueError("batch_size must be at least 1")
    
            fallback_speed_mps = max(
                float(fallback_speed_mps),
                0.5,
            )
    
            # Build valid candidate-specific source/destination pairs.
            pairs: list[dict[str, Any]] = []
    
            for case_id, candidate in candidate_cases.items():
    
                contract, nearest_distance_m, nearest_lon, nearest_lat = candidate
    
                if (
                    contract.homeLongitude is None
                    or contract.homeLatitude is None
                    or nearest_lon is None
                    or nearest_lat is None
                ):
                    continue
    
                try:
                    source_lon = float(nearest_lon)
                    source_lat = float(nearest_lat)
                    destination_lon = float(contract.homeLongitude)
                    destination_lat = float(contract.homeLatitude)
    
                except (TypeError, ValueError):
                    logger.warning(
                        "Skipping OSRM candidate with invalid coordinates: caseId=%s",
                        case_id,
                    )
                    continue
    
                if not (
                    self._is_valid_coordinate(source_lon, source_lat)
                    and self._is_valid_coordinate(
                        destination_lon,
                        destination_lat,
                    )
                ):
                    logger.warning(
                        "Skipping OSRM candidate with out-of-range coordinates: caseId=%s",
                        case_id,
                    )
                    continue
    
                pairs.append(
                    {
                        "case_id": int(case_id),
                        "source": (source_lon, source_lat),
                        "destination": (
                            destination_lon,
                            destination_lat,
                        ),
                    }
                )
    
            if not pairs:
                return results
    
            async with httpx.AsyncClient(timeout=20.0) as client:
    
                for batch_start in range(0, len(pairs), batch_size):
    
                    batch = pairs[
                        batch_start:batch_start + batch_size
                    ]
    
                    # If all candidates share the same source coordinate
                    # (typical for POINT features), use one source and N
                    # destinations. This produces a 1 x N matrix.
                    first_source = batch[0]["source"]
    
                    common_source = all(
                        pair["source"] == first_source
                        for pair in batch
                    )
    
                    if common_source:
    
                        coordinates = [
                            first_source,
                            *[
                                pair["destination"]
                                for pair in batch
                            ],
                        ]
    
                        source_indexes = "0"
    
                        destination_indexes = ";".join(
                            str(index)
                            for index in range(1, len(coordinates))
                        )
    
                    else:
                        # For LINESTRING features, each candidate may have a
                        # different closest point on the route. Build paired
                        # source/destination coordinates:
                        #
                        # source 0 -> destination 0
                        # source 1 -> destination 1
                        # ...
                        #
                        # OSRM returns an N x N matrix; we use its diagonal.
                        coordinates = []
    
                        for pair in batch:
                            coordinates.append(pair["source"])
                            coordinates.append(pair["destination"])
    
                        source_indexes = ";".join(
                            str(index * 2)
                            for index in range(len(batch))
                        )
    
                        destination_indexes = ";".join(
                            str(index * 2 + 1)
                            for index in range(len(batch))
                        )
    
                    coordinate_string = ";".join(
                        f"{longitude},{latitude}"
                        for longitude, latitude in coordinates
                    )
    
                    url = (
                        f"{osrm_base_url.rstrip('/')}/table/v1/"
                        f"{osrm_profile}/{coordinate_string}"
                    )
    
                    params = {
                        "sources": source_indexes,
                        "destinations": destination_indexes,
                        "annotations": "distance,duration",
                    }
    
                    batch_distances = None
                    batch_durations = None
    
                    try:
                        response = await client.get(
                            url,
                            params=params,
                        )
                        response.raise_for_status()
    
                        data = response.json()
    
                        if data.get("code") == "Ok":
                            batch_distances = data.get("distances")
                            batch_durations = data.get("durations")
                        else:
                            logger.warning(
                                "OSRM Table returned code=%s for candidate batch starting at %s",
                                data.get("code"),
                                batch_start,
                            )
    
                    except (
                        httpx.HTTPError,
                        ValueError,
                        KeyError,
                    ):
                        logger.exception(
                            "OSRM Table request failed for candidate batch starting at %s",
                            batch_start,
                        )
    
                    # Read OSRM results. For common source, use row 0.
                    # For candidate-specific sources, use the matrix diagonal.
                    for index, pair in enumerate(batch):
    
                        distance_m = None
                        duration_sec = None
    
                        try:
                            if common_source:
                                distance_m = batch_distances[0][index]
                                duration_sec = batch_durations[0][index]
                            else:
                                distance_m = batch_distances[index][index]
                                duration_sec = batch_durations[index][index]
    
                        except (
                            TypeError,
                            IndexError,
                            KeyError,
                        ):
                            distance_m = None
                            duration_sec = None
    
                        if (
                            distance_m is not None
                            and duration_sec is not None
                        ):
                            results[pair["case_id"]] = (
                                float(distance_m),
                                float(duration_sec),
                            )
                            continue
    
                        # OSRM can return null for unreachable destinations.
                        # Use straight-line distance only as a fallback.
                        source_lon, source_lat = pair["source"]
                        destination_lon, destination_lat = pair["destination"]
    
                        straight_distance_m = self._haversine_meters(
                            source_lon,
                            source_lat,
                            destination_lon,
                            destination_lat,
                        )
    
                        estimated_duration_sec = (
                            straight_distance_m / fallback_speed_mps
                        )
    
                        results[pair["case_id"]] = (
                            float(straight_distance_m),
                            float(estimated_duration_sec),
                        )
    
            return results

    
