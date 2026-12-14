import httpx
import math
import logging
import requests
from typing import List, Dict, Any, Optional, Tuple
from app.config import settings
from app.core.constants import TravelMode

logger = logging.getLogger(__name__)

class OSRMService:
    def __init__(
        self,
        base_url: str = settings.OSRM_BASE_URL,
        foot_url: str = settings.OSRM_FOOT_URL,
    ):
        self.base_url = base_url.rstrip("/")
        self.foot_url = foot_url.rstrip("/")


    async def match_route(self, points: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if len(points) < 2:
            return None
        coords = ";".join([f"{p['longitude']:.6f},{p['latitude']:.6f}" for p in points])
        url = f"{self.base_url}/match/v1/driving/{coords}"
        
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(url, params={"overview": "full", "geometries": "geojson"})
            if res.status_code == 200 and res.json().get("code") == "Ok":
                return res.json()["matchings"][0]
            return None

    async def table_matrix(self, locations: List[List[float]]) -> Dict[str, Any]:
        coords = ";".join([f"{loc[0]:.6f},{loc[1]:.6f}" for loc in locations])
        url = f"{self.base_url}/table/v1/driving/{coords}"
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(url, params={"annotations": "duration,distance"})
            return res.json() if res.status_code == 200 else {}

    async def get_table_matrix(
        self, 
        origin: Tuple[float, float], 
        destinations: List[Tuple[float, float]], 
        mode: str
    ) -> List[Optional[float]]:
        """
        Calls OSRM Table API from 1 origin (lon, lat) to N destinations [(lon, lat), ...].
        Returns array of distances (meters) or durations (seconds).
        """
        if not destinations:
            return []

        # Format coordinates: origin;dest1;dest2...
        coords_str = f"{origin[0]},{origin[1]};" + ";".join([f"{d[0]},{d[1]}" for d in destinations])
        dest_indices = ";".join([str(i) for i in range(1, len(destinations) + 1)])
        
        annotation = "distance" if mode == "distance" else "duration"
        endpoint = f"{self.base_url}/table/v1/driving/{coords_str}"
        
        params = {
            "sources": "0",
            "destinations": dest_indices,
            "annotations": annotation
        }

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(endpoint, params=params)
            
            if response.status_code != 200:
                raise RuntimeError(f"OSRM Error ({response.status_code}): {response.text}")

            data = response.json()
            if data.get("code") != "Ok":
                raise RuntimeError(f"OSRM returned non-OK code: {data.get('code')}")

            key = "distances" if mode == "distance" else "durations"
            return data[key][0]

    
    async def get_table_distance_duration(
        self,
        origin: tuple[float, float],
        destinations: list[tuple[float, float]],
        mode: str,
        batch_size: int = 50,
    ) -> list[dict]:

        if not destinations:
            return []

        results = []
        profile = "driving"

        async with httpx.AsyncClient(timeout=60.0) as client:

            for start in range(0, len(destinations), batch_size):

                batch = destinations[start:start + batch_size]

                coordinates = [origin] + batch

                coord_string = ";".join(
                    f"{lon},{lat}"
                    for lon, lat in coordinates
                )

                url = (
                    f"{self.base_url}/table/v1/"
                    f"{profile}/{coord_string}"
                )

                params = {
                    "sources": "0",
                    "destinations": ";".join(
                        str(i)
                        for i in range(1, len(coordinates))
                    ),
                    "annotations": "distance,duration",
                }

                response = await client.get(url, params=params)

                if response.status_code != 200:
                    raise RuntimeError(
                        f"OSRM HTTP Error ({response.status_code}): "
                        f"{response.text}"
                    )

                data = response.json()

                if data.get("code") != "Ok":
                    raise RuntimeError(
                        f"OSRM Error: {data.get('code')} - "
                        f"{data.get('message')}"
                    )

                distances = data.get("distances", [[]])[0]
                durations = data.get("durations", [[]])[0]

                if len(distances) != len(batch) or len(durations) != len(batch):
                    raise RuntimeError(
                        "OSRM returned an unexpected matrix size"
                    )

                for distance, duration in zip(distances, durations):

                    results.append({
                        "distance_m": distance,
                        "duration_sec": duration,
                    })

        return results

    async def get_travel_matrix(
        self, 
        origins: List[Tuple[float, float]], 
        destinations: List[Tuple[float, float]]
    ) -> Tuple[List[List[Optional[float]]], List[List[Optional[float]]]]:
        """
        Calls OSRM Table API from M origins to N destinations.
        Returns matrices for (durations_in_sec, distances_in_meters).
        """
        all_coords = origins + destinations
        coords_str = ";".join([f"{lon},{lat}" for lon, lat in all_coords])
        
        src_indices = ";".join([str(i) for i in range(len(origins))])
        dest_indices = ";".join([str(i) for i in range(len(origins), len(all_coords))])
        
        endpoint = f"{self.base_url}/table/v1/driving/{coords_str}"
        params = {
            "sources": src_indices,
            "destinations": dest_indices,
            "annotations": "duration,distance"
        }
        
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.get(endpoint, params=params)
            if res.status_code == 200:
                data = res.json()
                if data.get("code") == "Ok":
                    return data.get("durations", []), data.get("distances", [])
        return [], []

    @staticmethod
    def get_route(start_coords: Tuple[float, float], end_coords: Tuple[float, float]) -> Dict[str, Any]:
        """
        start_coords & end_coords are (longitude, latitude) tuples.
        """
        start_lon, start_lat = start_coords
        end_lon, end_lat = end_coords
        
        url = f"{settings.OSRM_BASE_URL}/{start_lon},{start_lat};{end_lon},{end_lat}?overview=full&geometries=geojson"
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        
        data = response.json()
        if not data.get("routes"):
            raise ValueError("No route found between coordinates")
            
        route = data["routes"][0]
        return {
            "distance": route["distance"],  # meters
            "duration": route["duration"],  # seconds
            "geometry": route["geometry"]   # GeoJSON dict
        }


    
    def snap_points(
        self,
        coordinates: List[Tuple[float, float]],
        headings: Optional[List[Optional[float]]] = None,
        accuracies: Optional[List[Optional[float]]] = None,
        batch_size: int = 20,
    ) -> List[Tuple[float, float, float, float]]:


        if not coordinates:
            return []

        if headings is not None and len(headings) != len(coordinates):
            raise ValueError("Headings length must match coordinates")

        if accuracies is not None and len(accuracies) != len(coordinates):
            raise ValueError("Accuracies length must match coordinates")

        headings = headings or [None] * len(coordinates)
        accuracies = accuracies or [None] * len(coordinates)

        MAX_SNAP_DISTANCE = 20.0
        CANDIDATE_COUNT = 5
        BEARING_TOLERANCE = 45
        MIN_MOVEMENT = 3.0

        # base_url = self.base_url.rstrip("/")
        snapped_points = []

        previous_original = None
        previous_snapped = None

        # ---------------------------------------------------------
        # Distance in meters
        # ---------------------------------------------------------
        def haversine(p1, p2):
            lon1, lat1 = map(math.radians, p1)
            lon2, lat2 = map(math.radians, p2)

            dlon = lon2 - lon1
            dlat = lat2 - lat1

            a = (
                math.sin(dlat / 2) ** 2
                + math.cos(lat1)
                * math.cos(lat2)
                * math.sin(dlon / 2) ** 2
            )

            return 6371000 * 2 * math.asin(
                math.sqrt(min(1.0, a))
            )

        # ---------------------------------------------------------
        # GPS movement bearing
        # ---------------------------------------------------------
        def calculate_bearing(p1, p2):
            lon1, lat1 = map(math.radians, p1)
            lon2, lat2 = map(math.radians, p2)

            dlon = lon2 - lon1

            x = math.sin(dlon) * math.cos(lat2)

            y = (
                math.cos(lat1) * math.sin(lat2)
                - math.sin(lat1) * math.cos(lat2)
                * math.cos(dlon)
            )

            return (
                math.degrees(math.atan2(x, y)) + 360
            ) % 360

        def bearing_difference(a, b):
            return abs((a - b + 180) % 360 - 180)

        # ---------------------------------------------------------
        # Get nearby road candidates using OSRM Nearest
        # ---------------------------------------------------------
        def get_candidates(
            coordinate,
            heading=None,
            accuracy=None,
        ):
            lon, lat = coordinate

            radius = MAX_SNAP_DISTANCE

            if accuracy is not None:
                try:
                    accuracy = float(accuracy)
                    if math.isfinite(accuracy) and accuracy > 0:
                        radius = min(
                            max(MAX_SNAP_DISTANCE, accuracy),
                            100.0,
                        )
                except (TypeError, ValueError):
                    pass

            params = {
                "number": CANDIDATE_COUNT,
                "radiuses": int(radius),
            }

            if heading is not None:
                bearing = int(round(float(heading))) % 360
                params["bearings"] = (
                    f"{bearing},{BEARING_TOLERANCE}"
                )

            url = (
                f"{self.foot_url}/nearest/v1/foot/"
                f"{lon},{lat}"
            )

            try:
                response = requests.get(
                    url,
                    params=params,
                    timeout=10,
                )
                response.raise_for_status()

                data = response.json()

            except requests.RequestException:
                # Retry without bearing constraint.
                # This prevents a bad bearing from stopping snapping.
                params.pop("bearings", None)

                response = requests.get(
                    url,
                    params=params,
                    timeout=10,
                )
                response.raise_for_status()

                data = response.json()

            if data.get("code") != "Ok":
                return []

            return [
                waypoint
                for waypoint in data.get("waypoints", [])
                if waypoint.get("location")
            ]

        # ---------------------------------------------------------
        # OSRM network distance between two road candidates
        # ---------------------------------------------------------
        def get_network_distance(origin, destination):
            if origin == destination:
                return 0.0

            coordinates_str = (
                f"{origin[0]},{origin[1]};"
                f"{destination[0]},{destination[1]}"
            )

            url = (
                f"{self.foot_url}/route/v1/foot/"
                f"{coordinates_str}"
            )

            response = requests.get(
                url,
                params={
                    "overview": "false",
                    "steps": "false",
                },
                timeout=15,
            )

            response.raise_for_status()
            data = response.json()

            if data.get("code") != "Ok":
                return None

            routes = data.get("routes", [])

            if not routes:
                return None

            return float(routes[0]["distance"])

        # ---------------------------------------------------------
        # Process GPS points sequentially
        # ---------------------------------------------------------
        for index, coordinate in enumerate(coordinates):

            original = (
                float(coordinate[0]),
                float(coordinate[1]),
            )

            # Keep original GPS point as safe fallback
            selected_point = original
            selected_candidate = None

            heading = headings[index]

            # Calculate heading from previous GPS point
            if heading is None and previous_original is not None:

                movement = haversine(
                    previous_original,
                    original,
                )

                if movement >= MIN_MOVEMENT:
                    heading = calculate_bearing(
                        previous_original,
                        original,
                    )

            if heading is not None:
                try:
                    heading = float(heading) % 360
                except (TypeError, ValueError):
                    heading = None

            accuracy = accuracies[index]

            try:
                accuracy = float(accuracy) if accuracy is not None else None

                if (
                    accuracy is not None
                    and (
                        not math.isfinite(accuracy)
                        or accuracy <= 0
                    )
                ):
                    accuracy = None

            except (TypeError, ValueError):
                accuracy = None

            # -----------------------------------------------------
            # Get nearest road candidates
            # -----------------------------------------------------
            try:
                candidates = get_candidates(
                    original,
                    heading,
                    accuracy,
                )

            except requests.RequestException as exc:
                print(
                    f"OSRM Nearest failed at point "
                    f"{index}: {exc}"
                )

                snapped_points.append(original)
                previous_original = original
                continue

            best_score = float("inf")

            # -----------------------------------------------------
            # Evaluate candidates
            # -----------------------------------------------------
            for candidate in candidates:

                location = candidate["location"]

                snapped = (
                    float(location[0]),
                    float(location[1]),
                )

                perpendicular_distance = float(
                    candidate.get("distance", 999999)
                )

                # Reject roads too far from GPS point
                if perpendicular_distance > MAX_SNAP_DISTANCE:
                    continue

                score = perpendicular_distance

                # Direction penalty
                if heading is not None and previous_original is not None:

                    movement = haversine(
                        previous_original,
                        original,
                    )

                    if movement >= MIN_MOVEMENT:

                        candidate_bearing = calculate_bearing(
                            previous_original,
                            snapped,
                        )

                        angle_diff = bearing_difference(
                            heading,
                            candidate_bearing,
                        )

                        score += angle_diff * 0.15

                # Network continuity penalty
                if previous_snapped is not None:

                    gps_distance = haversine(
                        previous_original,
                        original,
                    )

                    try:
                        network_distance = get_network_distance(
                            previous_snapped,
                            snapped,
                        )

                    except requests.RequestException:
                        network_distance = None

                    if network_distance is None:
                        score += 100

                    else:
                        # Penalize network route much longer
                        # than the observed GPS movement.
                        difference = abs(
                            network_distance - gps_distance
                        )

                        score += min(
                            difference * 0.5,
                            100,
                        )

                if score < best_score:
                    best_score = score
                    selected_candidate = candidate
                    selected_point = snapped

            # -----------------------------------------------------
            # Save selected snapped coordinate
            # -----------------------------------------------------
            snapped_points.append(selected_point)

            if selected_candidate is not None:
                previous_snapped = selected_point

            previous_original = original

        return snapped_points

    # 2. Simple Route API wrapper
    def simple_route(
        self,
        coordinates: List[Tuple[float, float]],
    ) -> Dict[str, Any]:


        empty_result = {
            "distance": 0.0,
            "duration": 0.0,
            "geometry": {
                "type": "LineString",
                "coordinates": [],
            },
        }

        if len(coordinates) < 2 :
            return empty_result

        # Remove consecutive duplicate coordinates
        route_coordinates = []

        for coordinate in coordinates:
            point = (
                float(coordinate[0]),
                float(coordinate[1]),
            )

            if (
                not route_coordinates
                or point != route_coordinates[-1]
            ):
                route_coordinates.append(point)

        if len(route_coordinates) < 2:
            return empty_result

        coordinates_str = ";".join(
            f"{lon},{lat}"
            for lon, lat in route_coordinates
        )

        url = (
            f"{self.foot_url.rstrip('/')}"
            f"/route/v1/foot/{coordinates_str}"
        )

        params = {
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
            "continue_straight": "false",
        }

        response = requests.get(
            url,
            params=params,
            timeout=60,
        )

        response.raise_for_status()
        data = response.json()

        if data.get("code") != "Ok" or not data.get("routes"):
            return empty_result

        route = data["routes"][0]

        geometry = route.get("geometry") or {
            "type": "LineString",
            "coordinates": [],
        }

        return {
            "distance": float(route.get("distance", 0.0)),
            "duration": float(route.get("duration", 0.0)),
            "geometry": geometry,
        }
    # 3. Find route using snapped points (Snap First -> Route Next)
    def find_route(
        self,
        coordinates: List[Tuple[float, float, float, float]],
        headings: Optional[List[Optional[float]]] = None,
        accuracies: Optional[List[Optional[float]]] = None,
    ) -> Dict[str, Any]:

        if not coordinates:
            return {
                "distance": 0.0,
                "duration": 0.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [],
                },
                "method": "nearest_snap_then_route",
                "original_coordinates": [],
                "snapped_coordinates": [],
            }

        # Step 1: Snap each GPS point to a nearby road
        snapped_coordinates = self.snap_points(
            coordinates=coordinates,
            headings=headings,
            accuracies=accuracies,
        )

        # Step 2: Generate actual road-network route
        result = self.simple_route(
            snapped_coordinates
        )

        result["method"] = "nearest_snap_then_route"
        result["original_coordinates"] = coordinates
        result["snapped_coordinates"] = snapped_coordinates

        return result


Coordinate = Tuple[float, float]  # (longitude, latitude)

class OSRMService_TravelMode:
    """
    OSRM routing service selected by travel mode.

    Supported modes:
        - CAR
        - MOTORCYCLE
        - BICYCLE
        - FOOT
    """

    def __init__(self, travel_mode: TravelMode):
        self.travel_mode = travel_mode

        self.base_url = self._get_base_url(
            travel_mode
        ).rstrip("/")

        self.profile = self._get_profile(
            travel_mode
        )

    # =========================================================
    # Travel Mode Configuration
    # =========================================================

    @staticmethod
    def _get_base_url(
        travel_mode: TravelMode,
    ) -> str:

        if travel_mode in (
            TravelMode.CAR,
            TravelMode.MOTORCYCLE,
        ):
            return settings.OSRM_CAR_URL

        if travel_mode == TravelMode.BICYCLE:
            return settings.OSRM_BICYCLE_URL

        if travel_mode == TravelMode.FOOT:
            return settings.OSRM_FOOT_URL

        raise ValueError(
            f"Unsupported travel mode: {travel_mode}"
        )

    @staticmethod
    def _get_profile(
        travel_mode: TravelMode,
    ) -> str:

        if travel_mode in (
            TravelMode.CAR,
            TravelMode.MOTORCYCLE,
        ):
            return "driving"

        if travel_mode == TravelMode.BICYCLE:
            return "cycling"

        if travel_mode == TravelMode.FOOT:
            return "foot"

        raise ValueError(
            f"Unsupported travel mode: {travel_mode}"
        )

    # =========================================================
    # URL Builder
    # =========================================================

    def _build_url(
        self,
        service: str,
        coordinates: List[Coordinate],
    ) -> str:

        if len(coordinates) < 2:
            raise ValueError(
                "At least two coordinates are required"
            )

        coordinate_string = ";".join(
            f"{lon},{lat}"
            for lon, lat in coordinates
        )

        return (
            f"{self.base_url}"
            f"/{service}/v1/{self.profile}"
            f"/{coordinate_string}"
        )

    # =========================================================
    # ROUTE
    # =========================================================

    async def get_route(
        self,
        coordinates: List[Coordinate],
        overview: str = "full",
        geometries: str = "geojson",
        steps: bool = True,
    ) -> Dict[str, Any]:

        url = self._build_url(
            service="route",
            coordinates=coordinates,
        )

        params = {
            "overview": overview,
            "geometries": geometries,
            "steps": str(steps).lower(),
        }

        async with httpx.AsyncClient(
            timeout=30.0
        ) as client:

            response = await client.get(
                url,
                params=params,
            )

            response.raise_for_status()

            data = response.json()

        if data.get("code") != "Ok":
            raise RuntimeError(
                f"OSRM routing failed: {data}"
            )

        return data

    # =========================================================
    # TABLE / DURATION MATRIX
    # =========================================================

    async def get_table(
        self,
        coordinates: List[Coordinate],
        annotations: str = "duration",
    ) -> List[List[float]]:

        url = self._build_url(
            service="table",
            coordinates=coordinates,
        )

        params = {
            "annotations": annotations,
        }

        async with httpx.AsyncClient(
            timeout=30.0
        ) as client:

            response = await client.get(
                url,
                params=params,
            )

            response.raise_for_status()

            data = response.json()

        if data.get("code") != "Ok":
            raise RuntimeError(
                f"OSRM table request failed: {data}"
            )

        return data.get(
            "durations",
            [],
        )

    # =========================================================
    # NEAREST / SNAP POINT
    # =========================================================

    async def get_nearest(
        self,
        coordinate: Coordinate,
        number: int = 1,
    ) -> Dict[str, Any]:

        lon, lat = coordinate

        url = (
            f"{self.base_url}"
            f"/nearest/v1/{self.profile}"
            f"/{lon},{lat}"
        )

        params = {
            "number": number,
        }

        async with httpx.AsyncClient(
            timeout=30.0
        ) as client:

            response = await client.get(
                url,
                params=params,
            )

            response.raise_for_status()

            data = response.json()

        if data.get("code") != "Ok":
            raise RuntimeError(
                f"OSRM nearest request failed: {data}"
            )

        return data