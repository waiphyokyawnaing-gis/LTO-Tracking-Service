import math
from typing import Any, Dict, List, Optional, Tuple
import requests
from app.config import settings

class OSRMService:
    def __init__(self, foot_url: str = settings.OSRM_FOOT_URL,
        ):
            self.foot_url = foot_url.rstrip("/")
    
    MAX_WAYPOINTS = 80

    def _get_session(self) -> requests.Session:
        session = getattr(self, "_session", None)
        if session is None:
            session = requests.Session()
            self._session = session
        return session

    @staticmethod
    def _haversine(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
        lon1, lat1 = map(math.radians, p1)
        lon2, lat2 = map(math.radians, p2)

        dlon = lon2 - lon1
        dlat = lat2 - lat1

        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        )
        return 6371000.0 * 2.0 * math.asin(math.sqrt(max(0.0, min(1.0, a))))

    @staticmethod
    def _calculate_bearing(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
        lon1, lat1 = map(math.radians, p1)
        lon2, lat2 = map(math.radians, p2)

        dlon = lon2 - lon1
        x = math.sin(dlon) * math.cos(lat2)
        y = (
            math.cos(lat1) * math.sin(lat2)
            - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
        )
        return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0

    @staticmethod
    def _bearing_difference(a: float, b: float) -> float:
        return abs((a - b + 180.0) % 360.0 - 180.0)

    @staticmethod
    def _deduplicate_coordinates(
        coordinates: List[Tuple[float, float]],
    ) -> List[Tuple[float, float]]:
        cleaned: List[Tuple[float, float]] = []
        for coord in coordinates:
            point = (float(coord[0]), float(coord[1]))
            if not cleaned or point != cleaned[-1]:
                cleaned.append(point)
        return cleaned

    @classmethod
    def _chunk_coordinates(
        cls,
        coordinates: List[Tuple[float, float]],
        chunk_size: int = MAX_WAYPOINTS,
    ) -> List[List[Tuple[float, float]]]:
        if len(coordinates) <= chunk_size:
            return [coordinates]

        chunks: List[List[Tuple[float, float]]] = []
        step = chunk_size - 1
        for start_idx in range(0, len(coordinates) - 1, step):
            chunk = coordinates[start_idx : start_idx + chunk_size]
            if len(chunk) >= 2:
                chunks.append(chunk)
        return chunks

    # =========================================================
    # 1. OSRM MAP MATCHING (Fast HMM Road Snapping + Geometry)
    # =========================================================
    def match_route(
        self,
        coordinates: List[Tuple[float, float]],
        accuracies: Optional[List[Optional[float]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Snap a GPS trace to the road network using OSRM's /match service
        and return road-following geometry, distance (m), and duration (s).
        Returns None if OSRM cannot produce a single continuous match.
        """
        cleaned = self._deduplicate_coordinates(coordinates)
        if len(cleaned) < 2:
            return None

        session = self._get_session()
        base_url = self.foot_url.rstrip("/")

        merged_coords: List[Tuple[float, float]] = []
        total_distance = 0.0
        total_duration = 0.0

        chunks = self._chunk_coordinates(cleaned)

        for chunk in chunks:
            coords_str = ";".join(f"{lon},{lat}" for lon, lat in chunk)
            url = f"{base_url}/match/v1/foot/{coords_str}"
            params = {
                "overview": "full",
                "geometries": "geojson",
                "steps": "false",
                "gaps": "ignore",
                "tidy": "true",
                "radiuses": ";".join(["30"] * len(chunk)),
            }

            response = session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if data.get("code") != "Ok":
                return None

            matchings = data.get("matchings", [])
            if len(matchings) != 1:
                # Split/unmatched gap -> fall back to snap_points + simple_route
                return None

            match = matchings[0]
            geom_coords = match.get("geometry", {}).get("coordinates", [])
            if len(geom_coords) < 2:
                return None

            chunk_matched = [(float(c[0]), float(c[1])) for c in geom_coords]
            if merged_coords and merged_coords[-1] == chunk_matched[0]:
                merged_coords.extend(chunk_matched[1:])
            else:
                merged_coords.extend(chunk_matched)

            total_distance += float(match.get("distance", 0.0))
            total_duration += float(match.get("duration", 0.0))

        return {
            "distance": total_distance,
            "duration": total_duration,
            "geometry": {
                "type": "LineString",
                "coordinates": merged_coords,
            },
        }

    # =========================================================
    # 2. SNAP POINTS TO NEAREST ROAD CANDIDATES
    # =========================================================
    def snap_points(
        self,
        coordinates: List[Tuple[float, float]],
        headings: Optional[List[Optional[float]]] = None,
        accuracies: Optional[List[Optional[float]]] = None,
    ) -> List[Tuple[float, float]]:
        if not coordinates:
            return []

        if headings is not None and len(headings) != len(coordinates):
            raise ValueError("Headings length must match coordinates")

        if accuracies is not None and len(accuracies) != len(coordinates):
            raise ValueError("Accuracies length must match coordinates")

        headings = headings or [None] * len(coordinates)
        accuracies = accuracies or [None] * len(coordinates)

        MAX_SNAP_DISTANCE = 25.0
        CANDIDATE_COUNT = 5
        BEARING_TOLERANCE = 45
        MIN_MOVEMENT = 3.0

        session = self._get_session()
        base_url = self.foot_url.rstrip("/")

        snapped_points: List[Tuple[float, float]] = []
        previous_original: Optional[Tuple[float, float]] = None

        def get_candidates(
            coordinate: Tuple[float, float],
            heading: Optional[float] = None,
            accuracy: Optional[float] = None,
        ) -> List[Dict[str, Any]]:
            lon, lat = coordinate
            radius = MAX_SNAP_DISTANCE

            if accuracy is not None and math.isfinite(accuracy) and accuracy > 0:
                radius = min(max(MAX_SNAP_DISTANCE, accuracy), 100.0)

            params: Dict[str, Any] = {
                "number": CANDIDATE_COUNT,
                "radiuses": int(radius),
            }

            if heading is not None:
                bearing = int(round(float(heading))) % 360
                params["bearings"] = f"{bearing},{BEARING_TOLERANCE}"

            url = f"{base_url}/nearest/v1/foot/{lon},{lat}"

            try:
                response = session.get(url, params=params, timeout=10)
                response.raise_for_status()
                data = response.json()
            except requests.RequestException:
                params.pop("bearings", None)
                response = session.get(url, params=params, timeout=10)
                response.raise_for_status()
                data = response.json()

            if data.get("code") != "Ok":
                return []

            return [
                wp for wp in data.get("waypoints", [])
                if wp.get("location")
            ]

        for index, coordinate in enumerate(coordinates):
            original = (float(coordinate[0]), float(coordinate[1]))

            # Reuse previous snapped point if GPS hasn't moved
            if previous_original is not None and original == previous_original:
                snapped_points.append(snapped_points[-1])
                continue

            selected_point = original
            heading = headings[index]

            if heading is None and previous_original is not None:
                movement = self._haversine(previous_original, original)
                if movement >= MIN_MOVEMENT:
                    heading = self._calculate_bearing(previous_original, original)

            if heading is not None:
                try:
                    heading = float(heading) % 360.0
                except (TypeError, ValueError):
                    heading = None

            accuracy = accuracies[index]
            try:
                accuracy = float(accuracy) if accuracy is not None else None
                if accuracy is not None and (not math.isfinite(accuracy) or accuracy <= 0):
                    accuracy = None
            except (TypeError, ValueError):
                accuracy = None

            try:
                candidates = get_candidates(original, heading, accuracy)
            except requests.RequestException:
                snapped_points.append(original)
                previous_original = original
                continue

            best_score = float("inf")

            for candidate in candidates:
                location = candidate["location"]
                snapped = (float(location[0]), float(location[1]))
                perpendicular_distance = float(candidate.get("distance", 999999.0))

                if perpendicular_distance > MAX_SNAP_DISTANCE:
                    continue

                score = perpendicular_distance

                if heading is not None and previous_original is not None:
                    movement = self._haversine(previous_original, original)
                    if movement >= MIN_MOVEMENT:
                        candidate_bearing = self._calculate_bearing(
                            previous_original,
                            snapped,
                        )
                        angle_diff = self._bearing_difference(heading, candidate_bearing)
                        score += angle_diff * 0.2

                if score < best_score:
                    best_score = score
                    selected_point = snapped

            snapped_points.append(selected_point)
            previous_original = original

        return snapped_points

    # =========================================================
    # 3. SIMPLE ROUTE API WRAPPER (With Automatic Chunking)
    # =========================================================
    def simple_route(
        self,
        coordinates: List[Tuple[float, float]],
    ) -> Dict[str, Any]:
        route_coordinates = self._deduplicate_coordinates(coordinates)
        if len(route_coordinates) < 2:
            raise ValueError("At least 2 distinct coordinates are required for OSRM route")

        session = self._get_session()
        base_url = self.foot_url.rstrip("/")

        merged_coords: List[Tuple[float, float]] = []
        total_distance = 0.0
        total_duration = 0.0

        for chunk in self._chunk_coordinates(route_coordinates):
            coordinates_str = ";".join(f"{lon},{lat}" for lon, lat in chunk)
            url = f"{base_url}/route/v1/foot/{coordinates_str}"
            params = {
                "overview": "full",
                "geometries": "geojson",
                "steps": "false",
                "continue_straight": "false",
            }

            response = session.get(url, params=params, timeout=60)
            response.raise_for_status()
            data = response.json()

            if data.get("code") != "Ok" or not data.get("routes"):
                raise ValueError(f"OSRM route failed with code: {data.get('code')}")

            route = data["routes"][0]
            geom_coords = route.get("geometry", {}).get("coordinates", [])
            if len(geom_coords) < 2:
                raise ValueError("OSRM route returned empty geometry")

            chunk_coords = [(float(c[0]), float(c[1])) for c in geom_coords]
            if merged_coords and merged_coords[-1] == chunk_coords[0]:
                merged_coords.extend(chunk_coords[1:])
            else:
                merged_coords.extend(chunk_coords)

            total_distance += float(route.get("distance", 0.0))
            total_duration += float(route.get("duration", 0.0))

        return {
            "distance": total_distance,
            "duration": total_duration,
            "geometry": {
                "type": "LineString",
                "coordinates": merged_coords,
            },
        }

    # =========================================================
    # 4. MAIN ENTRYPOINT USED BY RouteService
    # =========================================================
    def find_route(
        self,
        coordinates: List[Tuple[float, float]],
        headings: Optional[List[Optional[float]]] = None,
        accuracies: Optional[List[Optional[float]]] = None,
    ) -> Dict[str, Any]:
        if len(coordinates) < 2:
            raise ValueError("At least 2 coordinates are required")

        # Fast path: 1-call HMM map matching on the road network
        try:
            matched = self.match_route(
                coordinates=coordinates,
                accuracies=accuracies,
            )
            if matched is not None:
                matched["method"] = "osrm_match"
                return matched
        except requests.RequestException:
            pass

        # Fallback path: snap each GPS point to nearest road, then route
        snapped_coordinates = self.snap_points(
            coordinates=coordinates,
            headings=headings,
            accuracies=accuracies,
        )

        result = self.simple_route(snapped_coordinates)
        result["method"] = "nearest_snap_then_route"
        result["snapped_coordinates"] = snapped_coordinates
        return result