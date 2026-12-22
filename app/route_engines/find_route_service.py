import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import requests

from app.config import settings

logger = logging.getLogger(__name__)


class OSRMService:
    MAX_WAYPOINTS = 80
    MAX_TRIP_WAYPOINTS = 100
    DEFAULT_MATCH_RADIUS_M = 20.0
    MIN_MATCH_RADIUS_M = 10.0
    MAX_MATCH_RADIUS_M = 30.0

    def __init__(self):
        self.profile = "driving"
        self.trip_url = settings.OSRM_TRIP_URL.rstrip("/")
<<<<<<< Updated upstream
=======
        # self.base_url = settings.OSRM_BASE_URL.rstrip("/")
>>>>>>> Stashed changes
        self._session: Optional[requests.Session] = None

    def _get_session(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
        return self._session

    # =========================================================
    # GEOMETRY & SANITIZATION HELPERS
    # =========================================================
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

    @classmethod
    def _is_valid_route_distance(
        cls,
        route_distance_m: float,
        start_anchor: Tuple[float, float],
        end_anchor: Tuple[float, float],
        max_ratio: float = 5.0,
        min_buffer_m: float = 3000.0,
    ) -> bool:
        straight_dist = cls._haversine(start_anchor, end_anchor)
        max_allowed = max(straight_dist * max_ratio, min_buffer_m)
        return route_distance_m <= max_allowed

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
    def _sanitize_accuracy(value: Optional[float]) -> Optional[float]:
        if value is None:
            return None
        try:
            acc = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(acc) or acc <= 0:
            return None
        return acc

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

    @staticmethod
    def _append_coords(
        merged: List[Tuple[float, float]],
        new_coords: List[Tuple[float, float]],
    ) -> None:
        if not new_coords:
            return
        if merged and merged[-1] == new_coords[0]:
            merged.extend(new_coords[1:])
        else:
            merged.extend(new_coords)

    @staticmethod
    def _merge_lines(
        existing_lines: List[List[Tuple[float, float]]],
        new_lines: List[List[Tuple[float, float]]],
    ) -> List[List[Tuple[float, float]]]:
        """
        Merge two lists of polylines. Only join end-to-end when the last
        point of the previous line matches the first point of the next line.
        Otherwise keep them as separate lines so no straight bridge is drawn.
        """
        result = [list(line) for line in existing_lines if len(line) >= 2]
        for line in new_lines:
            if len(line) < 2:
                continue
            if result and result[-1][-1] == line[0]:
                result[-1].extend(line[1:])
            else:
                result.append(list(line))
        return result

    @classmethod
    def _filter_gps_drift(
        cls,
        coordinates: List[Tuple[float, float]],
        accuracies: Optional[List[Optional[float]]] = None,
        headings: Optional[List[Optional[float]]] = None,
        min_distance_m: float = 15.0,
        max_accuracy_m: float = 100.0,
    ) -> Tuple[
        List[Tuple[float, float]],
        List[Optional[float]],
        List[Optional[float]],
    ]:
        n = len(coordinates)
        if n <= 2:
            return (
                [(float(c[0]), float(c[1])) for c in coordinates],
                (
                    [cls._sanitize_accuracy(a) for a in accuracies]
                    if accuracies is not None
                    else [None] * n
                ),
                (list(headings) if headings is not None else [None] * n),
            )

        filtered_coords: List[Tuple[float, float]] = []
        filtered_accs: List[Optional[float]] = []
        filtered_headings: List[Optional[float]] = []
        last_idx = n - 1

        for idx, coord in enumerate(coordinates):
            point = (float(coord[0]), float(coord[1]))
            acc = (
                cls._sanitize_accuracy(accuracies[idx])
                if accuracies is not None and idx < len(accuracies)
                else None
            )
            hdg = headings[idx] if headings is not None and idx < len(headings) else None

            if idx == 0 or idx == last_idx:
                filtered_coords.append(point)
                filtered_accs.append(acc)
                filtered_headings.append(hdg)
                continue

            if acc is not None and acc > max_accuracy_m:
                continue

            if cls._haversine(filtered_coords[-1], point) < min_distance_m:
                continue

            filtered_coords.append(point)
            filtered_accs.append(acc)
            filtered_headings.append(hdg)

        return filtered_coords, filtered_accs, filtered_headings

    # =========================================================
    # 1. OSRM MAP MATCHING
    # =========================================================
    def match_route(
        self,
        coordinates: List[Tuple[float, float]],
        accuracies: Optional[List[Optional[float]]] = None,
        timestamps: Optional[List[int]] = None,
    ) -> Optional[Dict[str, Any]]:
        if len(coordinates) < 2:
            return None

        cleaned_coords: List[Tuple[float, float]] = []
        cleaned_accs: List[Optional[float]] = []
        cleaned_ts: List[int] = []

        for idx, coord in enumerate(coordinates):
            point = (float(coord[0]), float(coord[1]))
            acc = (
                self._sanitize_accuracy(accuracies[idx])
                if accuracies is not None and idx < len(accuracies)
                else None
            )
            ts = (
                int(timestamps[idx])
                if timestamps is not None and idx < len(timestamps) and timestamps[idx] is not None
                else None
            )

            if not cleaned_coords or point != cleaned_coords[-1]:
                cleaned_coords.append(point)
                cleaned_accs.append(acc)
                if ts is not None:
                    cleaned_ts.append(ts)

        if len(cleaned_coords) < 2:
            return None

        # Ensure timestamps are strictly non-decreasing if provided
        has_valid_ts = len(cleaned_ts) == len(cleaned_coords) and all(
            cleaned_ts[i] <= cleaned_ts[i + 1]
            for i in range(len(cleaned_ts) - 1)
        )

        session = self._get_session()
        merged_coords: List[Tuple[float, float]] = []
        total_distance = 0.0
        total_duration = 0.0

        step = self.MAX_WAYPOINTS - 1
        for start_idx in range(0, max(1, len(cleaned_coords) - 1), step):
            end_idx = start_idx + self.MAX_WAYPOINTS
            chunk = cleaned_coords[start_idx:end_idx]
            chunk_accs = cleaned_accs[start_idx:end_idx]
            chunk_ts = cleaned_ts[start_idx:end_idx] if has_valid_ts else None

            if len(chunk) < 2:
                continue

            radiuses = [
                str(
                    int(
                        round(
                            min(
                                max(
                                    acc if acc is not None else self.DEFAULT_MATCH_RADIUS_M,
                                    self.MIN_MATCH_RADIUS_M,
                                ),
                                self.MAX_MATCH_RADIUS_M,
                            )
                        )
                    )
                )
                for acc in chunk_accs
            ]

            coords_str = ";".join(f"{lon},{lat}" for lon, lat in chunk)
            url = f"{self.base_url}/match/v1/{self.profile}/{coords_str}"
            params = {
                "overview": "full",
                "geometries": "geojson",
                "steps": "false",
                "gaps": "split",
                "tidy": "true",
                "radiuses": ";".join(radiuses),
            }

            if chunk_ts and len(chunk_ts) == len(chunk):
                params["timestamps"] = ";".join(str(t) for t in chunk_ts)

            response = session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if data.get("code") != "Ok":
                return None

            matchings = data.get("matchings", [])
            if len(matchings) != 1:
                return None

            match = matchings[0]
            geom_coords = match.get("geometry", {}).get("coordinates", [])
            if len(geom_coords) < 2:
                return None

            chunk_distance = float(match.get("distance", 0.0))

            # Reject far detour matches (e.g. snapping to distant parallel/same-name roads)
            raw_chunk_dist = sum(
                self._haversine(chunk[i], chunk[i + 1])
                for i in range(len(chunk) - 1)
            )
            if chunk_distance > max(raw_chunk_dist * 3.0, 500.0):
                logger.warning(
                    "Rejected far detour match: osrm=%.1fm, raw=%.1fm",
                    chunk_distance,
                    raw_chunk_dist,
                )
                return None

            chunk_matched = [(float(c[0]), float(c[1])) for c in geom_coords]
            self._append_coords(merged_coords, chunk_matched)
            total_distance += chunk_distance
            total_duration += float(match.get("duration", 0.0))

            if end_idx >= len(cleaned_coords):
                break

        return {
            "distance": total_distance,
            "duration": total_duration,
            "geometry": {
                "type": "LineString",
                "coordinates": merged_coords,
            },
        }

    # =========================================================
    # 2. SNAP POINTS TO NEAREST ROAD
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

        MAX_SNAP_DISTANCE = 20.0
        CANDIDATE_COUNT = 5
        BEARING_TOLERANCE = 45
        MIN_MOVEMENT = 3.0
        HEADING_WEIGHT = 0.8

        session = self._get_session()
        snapped_points: List[Tuple[float, float]] = []
        previous_original: Optional[Tuple[float, float]] = None

        def get_candidates(
            coordinate: Tuple[float, float],
            heading: Optional[float] = None,
            accuracy: Optional[float] = None,
        ) -> List[Dict[str, Any]]:
            lon, lat = coordinate
            radius = MAX_SNAP_DISTANCE
            if accuracy is not None:
                radius = min(max(MAX_SNAP_DISTANCE, accuracy), 60.0)

            params: Dict[str, Any] = {
                "number": CANDIDATE_COUNT,
                "radiuses": int(radius),
            }
            if heading is not None:
                params["bearings"] = f"{int(round(heading)) % 360},{BEARING_TOLERANCE}"

            url = f"{self.base_url}/nearest/v1/{self.profile}/{lon},{lat}"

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

            return [wp for wp in data.get("waypoints", []) if wp.get("location")]

        for index, coordinate in enumerate(coordinates):
            original = (float(coordinate[0]), float(coordinate[1]))

            if previous_original is not None and original == previous_original:
                snapped_points.append(snapped_points[-1])
                continue

            selected_point = original
            movement = (
                self._haversine(previous_original, original)
                if previous_original is not None
                else 0.0
            )

            heading = headings[index]
            if heading is None and movement >= MIN_MOVEMENT:
                heading = self._calculate_bearing(previous_original, original)

            if heading is not None:
                try:
                    heading = float(heading) % 360.0
                except (TypeError, ValueError):
                    heading = None

            accuracy = self._sanitize_accuracy(accuracies[index])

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
                if heading is not None and movement >= MIN_MOVEMENT:
                    candidate_bearing = self._calculate_bearing(
                        previous_original, snapped
                    )
                    score += self._bearing_difference(heading, candidate_bearing) * HEADING_WEIGHT

                if score < best_score:
                    best_score = score
                    selected_point = snapped

            snapped_points.append(selected_point)
            previous_original = original

        return snapped_points

    # =========================================================
    # 3. SIMPLE ROUTE API WRAPPER
    # =========================================================
    def simple_route(
        self,
        coordinates: List[Tuple[float, float]],
    ) -> Dict[str, Any]:
        route_coordinates = self._deduplicate_coordinates(coordinates)
        if len(route_coordinates) < 2:
            raise ValueError("At least 2 distinct coordinates are required for OSRM route")

        session = self._get_session()
        merged_coords: List[Tuple[float, float]] = []
        total_distance = 0.0
        total_duration = 0.0

        for chunk in self._chunk_coordinates(route_coordinates):
            coordinates_str = ";".join(f"{lon},{lat}" for lon, lat in chunk)
            url = f"{self.base_url}/route/v1/{self.profile}/{coordinates_str}"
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

            self._append_coords(
                merged_coords, [(float(c[0]), float(c[1])) for c in geom_coords]
            )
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
    # 4. TRIP API
    # =========================================================
    # def simple_trip(
    #     self,
    #     coordinates: List[Tuple[float, float]],
    # ) -> Dict[str, Any]:
    #     trip_coordinates = self._deduplicate_coordinates(coordinates)
    #     if len(trip_coordinates) < 2:
    #         raise ValueError("At least 2 distinct coordinates are required for OSRM trip")

    #     if len(trip_coordinates) > self.MAX_TRIP_WAYPOINTS:
    #         raise ValueError(
    #             f"OSRM Trip supports a maximum of {self.MAX_TRIP_WAYPOINTS} coordinates per request"
    #         )

    #     session = self._get_session()
    #     coordinates_str = ";".join(f"{lon},{lat}" for lon, lat in trip_coordinates)
    #     url = f"{self.trip_url}/v1/{self.profile}/{coordinates_str}"

    #     params = {
    #         "roundtrip": "false",
    #         "source": "first",
    #         "destination": "last",
    #         "overview": "full",
    #         "geometries": "geojson",
    #         "steps": "false",
    #     }

    #     response = session.get(url, params=params, timeout=120)
    #     response.raise_for_status()
    #     data = response.json()

    #     if data.get("code") != "Ok" or not data.get("trips"):
    #         raise ValueError(f"OSRM trip failed with code: {data.get('code')}")

    #     trip = data["trips"][0]
    #     geom_coords = trip.get("geometry", {}).get("coordinates", [])
    #     if len(geom_coords) < 2:
    #         raise ValueError("OSRM trip returned empty geometry")

    #     waypoints = data.get("waypoints", [])
    #     optimized_order = [
    #         original_idx
    #         for original_idx, _ in sorted(
    #             enumerate(waypoints),
    #             key=lambda item: item[1].get("waypoint_index", 0),
    #         )
    #     ]

    #     return {
    #         "distance": float(trip.get("distance", 0.0)),
    #         "duration": float(trip.get("duration", 0.0)),
    #         "geometry": {
    #             "type": "LineString",
    #             "coordinates": [(float(c[0]), float(c[1])) for c in geom_coords],
    #         },
    #         "waypoints": waypoints,
    #         "optimized_order": optimized_order,
    #     }

    # def find_trip(
    #     self,
    #     coordinates: List[Tuple[float, float]],
    #     headings: Optional[List[Optional[float]]] = None,
    #     accuracies: Optional[List[Optional[float]]] = None,
    # ) -> Dict[str, Any]:
    #     if len(coordinates) < 2:
    #         raise ValueError("At least 2 coordinates are required for find_trip")

    #     clean_coords, clean_accs, clean_headings = self._filter_gps_drift(
    #         coordinates=coordinates,
    #         accuracies=accuracies,
    #         headings=headings,
    #         min_distance_m=15.0,
    #         max_accuracy_m=100.0,
    #     )

    #     snapped_coordinates = self.snap_points(
    #         coordinates=clean_coords,
    #         headings=clean_headings,
    #         accuracies=clean_accs,
    #     )

    #     result = self.simple_trip(snapped_coordinates)
    #     result["method"] = "drift_filtered_snap_then_trip"
    #     result["snapped_coordinates"] = snapped_coordinates
    #     return result

    # =========================================================
    # 5. HYBRID ROUTE WITH CHUNKING & RECURSIVE ISOLATION
    # =========================================================
    def _route_chunk_recursive(
        self,
        coordinates: List[Tuple[float, float]],
        accuracies: Optional[List[Optional[float]]] = None,
        timestamps: Optional[List[int]] = None,
        max_depth: int = 4,
    ) -> Dict[str, Any]:
        """
        Try to route a chunk via match_route -> snap + simple_route.
        If both fail and the chunk has > 2 points, split it in half recursively
        to isolate the bad GPS point(s). Returns empty lines on failure
        so no straight line is ever drawn across buildings or rivers.
        """
        if len(coordinates) < 2:
            return {
                "lines": [],
                "distance": 0.0,
                "duration": 0.0,
                "method": "insufficient_points",
            }

        # 1. Try match_route (with tight radiuses, gaps=split, timestamps, detour check)
        try:
            matched = self.match_route(
                coordinates,
                accuracies=accuracies,
                timestamps=timestamps,
            )
            matched_coords = (
                matched.get("geometry", {}).get("coordinates")
                if matched
                else None
            ) or (matched.get("coordinates") if matched else None)

            if matched_coords and len(matched_coords) >= 2:
                return {
                    "lines": [matched_coords],
                    "distance": float(matched.get("distance", 0.0)),
                    "duration": float(matched.get("duration", 0.0)),
                    "method": "osrm_match_hybrid",
                }
        except (requests.RequestException, TypeError, ValueError) as exc:
            logger.warning("OSRM match_route failed (pts=%d): %s", len(coordinates), exc)

        # 2. Try snap_points + simple_route (with distance validation)
        try:
            snapped = self.snap_points(
                coordinates,
                accuracies=accuracies,
            )
            routed = self.simple_route(coordinates=snapped)
            routed_coords = (
                routed.get("geometry", {}).get("coordinates")
                if routed
                else None
            ) or (routed.get("coordinates") if routed else None)

            if routed_coords and len(routed_coords) >= 2:
                route_distance = float(routed.get("distance", 0.0))
                raw_chunk_dist = sum(
                    self._haversine(coordinates[i], coordinates[i + 1])
                    for i in range(len(coordinates) - 1)
                )

                # လမ်းကြောင်းက မူလအကွာအဝေးထက် 3 ဆထက် မကျော်မှ လက်ခံမယ် (detour ကာကွယ်ရန်)
                if route_distance <= max(raw_chunk_dist * 3.0, 500.0):
                    return {
                        "lines": [routed_coords],
                        "distance": route_distance,
                        "duration": float(routed.get("duration", 0.0)),
                        "method": "nearest_snap_then_route_hybrid",
                    }
                else:
                    logger.warning(
                        "Rejected simple_route detour: route=%.1fm, raw=%.1fm",
                        route_distance,
                        raw_chunk_dist,
                    )
        except (requests.RequestException, TypeError, ValueError) as exc:
            logger.warning("OSRM snap + simple_route failed (pts=%d): %s", len(coordinates), exc)

        # 3. Isolate bad points by splitting the chunk in half
        if len(coordinates) > 2 and max_depth > 0:
            mid = len(coordinates) // 2
            left_accs = accuracies[: mid + 1] if accuracies else None
            right_accs = accuracies[mid:] if accuracies else None
            left_ts = timestamps[: mid + 1] if timestamps else None
            right_ts = timestamps[mid:] if timestamps else None

            left = self._route_chunk_recursive(
                coordinates[: mid + 1],
                accuracies=left_accs,
                timestamps=left_ts,
                max_depth=max_depth - 1,
            )
            right = self._route_chunk_recursive(
                coordinates[mid:],
                accuracies=right_accs,
                timestamps=right_ts,
                max_depth=max_depth - 1,
            )

            merged_lines = self._merge_lines(left["lines"], right["lines"])

            methods: List[str] = []
            for m in (left["method"], right["method"]):
                for part in m.split("+"):
                    if part and part not in methods:
                        methods.append(part)

            return {
                "lines": merged_lines,
                "distance": left["distance"] + right["distance"],
                "duration": left["duration"] + right["duration"],
                "method": "+".join(methods) if methods else "linear_fallback",
            }

        # 4. Last resort: return empty lines so no straight-line bridge is created
        return {
            "lines": [],
            "distance": 0.0,
            "duration": 0.0,
            "method": "linear_fallback",
        }

    def find_hybrid_route(
        self,
        coordinates: List[Tuple[float, float]],
        chunk_size: int = 30,
        accuracies: Optional[List[Optional[float]]] = None,
        timestamps: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        """
        Split long segments into overlapping chunks (1-point overlap),
        route each chunk with recursive isolation on failure, and return
        a LineString (if unbroken) or MultiLineString (if a gap occurred).
        """
        if len(coordinates) < 2:
            return {
                "geometry": {"type": "LineString", "coordinates": []},
                "distance": 0.0,
                "duration": 0.0,
                "method": "insufficient_points",
                "segment_methods": [],
                "anchor_indices": [],
            }

        all_lines: List[List[Tuple[float, float]]] = []
        total_distance = 0.0
        total_duration = 0.0
        segment_methods: List[str] = []

        step = max(2, chunk_size - 1)  # 1-point overlap between chunks
        for start in range(0, len(coordinates) - 1, step):
            chunk = coordinates[start : start + chunk_size]
            if len(chunk) < 2:
                continue

            chunk_accs = accuracies[start : start + chunk_size] if accuracies else None
            chunk_ts = timestamps[start : start + chunk_size] if timestamps else None

            res = self._route_chunk_recursive(
                chunk,
                accuracies=chunk_accs,
                timestamps=chunk_ts,
            )
            all_lines = self._merge_lines(all_lines, res["lines"])

            total_distance += res["distance"]
            total_duration += res["duration"]
            segment_methods.append(res["method"])

        unique_methods: List[str] = []
        for m in segment_methods:
            for part in m.split("+"):
                if part and part not in unique_methods:
                    unique_methods.append(part)

        # Build valid GeoJSON geometry without any fake straight-line bridges
        if len(all_lines) == 0:
            geometry = {"type": "LineString", "coordinates": []}
            method = "match_failed"
        elif len(all_lines) == 1:
            geometry = {"type": "LineString", "coordinates": all_lines[0]}
            method = "+".join(unique_methods) if unique_methods else "linear_fallback"
        else:
            geometry = {"type": "MultiLineString", "coordinates": all_lines}
            method = "+".join(unique_methods) if unique_methods else "linear_fallback"

        return {
            "geometry": geometry,
            "distance": total_distance,
            "duration": total_duration,
            "method": method,
            "segment_methods": segment_methods,
            "anchor_indices": list(range(len(coordinates))),
        }
