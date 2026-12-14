
from datetime import timedelta

from pyproj import CRS, Transformer

from shapely.geometry import (
    LineString,
    MultiLineString,
    Point
)

from shapely.ops import (
    linemerge,
    transform,
    substring
)


class RouteInterpolationService:

    def __init__(self, snap_tolerance_m: float = 50.0):
        self.snap_tolerance_m = snap_tolerance_m

    @staticmethod
    def _prepare_lines(route_geometry):

        if route_geometry is None or route_geometry.is_empty:
            return []

        if isinstance(route_geometry, LineString):
            return [route_geometry]

        if isinstance(route_geometry, MultiLineString):

            merged = linemerge(route_geometry)

            if isinstance(merged, LineString):
                return [merged]

            if isinstance(merged, MultiLineString):
                return list(merged.geoms)

        return []

    @staticmethod
    def _get_transformers(line):

        centroid = line.centroid

        local_crs = CRS.from_proj4(
            f"+proj=aeqd "
            f"+lat_0={centroid.y} "
            f"+lon_0={centroid.x} "
            f"+datum=WGS84 "
            f"+units=m "
            f"+no_defs"
        )

        forward = Transformer.from_crs(
            "EPSG:4326",
            local_crs,
            always_xy=True
        )

        inverse = Transformer.from_crs(
            local_crs,
            "EPSG:4326",
            always_xy=True
        )

        return forward, inverse

    def extract_segment(
        self,
        route_geometry,
        start_lon,
        start_lat,
        end_lon,
        end_lat
    ):

        lines = self._prepare_lines(route_geometry)

        if not lines:
            return None

        candidates = []

        for original_line in lines:

            if original_line.length <= 0:
                continue

            forward, inverse = self._get_transformers(
                original_line
            )

            metric_line = transform(
                forward.transform,
                original_line
            )

            start_point = transform(
                forward.transform,
                Point(start_lon, start_lat)
            )

            end_point = transform(
                forward.transform,
                Point(end_lon, end_lat)
            )

            start_snap_distance = (
                metric_line.distance(start_point)
            )

            end_snap_distance = (
                metric_line.distance(end_point)
            )

            if (
                start_snap_distance > self.snap_tolerance_m
                or end_snap_distance > self.snap_tolerance_m
            ):
                continue

            start_distance = metric_line.project(
                start_point
            )

            end_distance = metric_line.project(
                end_point
            )

            # The route geometry must be traversed
            # in the same direction as tracking records.
            if end_distance < start_distance:

                metric_line = LineString(
                    list(metric_line.coords)[::-1]
                )

                start_distance = metric_line.project(
                    start_point
                )

                end_distance = metric_line.project(
                    end_point
                )

            if end_distance <= start_distance:
                continue

            segment = substring(
                metric_line,
                start_distance,
                end_distance
            )

            if (
                not isinstance(segment, LineString)
                or segment.length <= 0
            ):
                continue

            candidates.append({
                "segment": transform(
                    inverse.transform,
                    segment
                ),
                "snapDistance": (
                    start_snap_distance + end_snap_distance
                ),
                "length": segment.length
            })

        if not candidates:
            return None

        # Prefer the route component whose endpoints
        # best match the actual GPS records.
        candidates.sort(
            key=lambda item: item["snapDistance"]
        )

        return candidates[0]["segment"]

    def generate_points(
        self,
        route_segment,
        start_record,
        end_record,
        interval_seconds=10
    ):

        if interval_seconds < 1:
            raise ValueError(
                "interval_seconds must be greater than zero"
            )

        start_time = start_record.dtTracked
        end_time = end_record.dtTracked

        total_seconds = (
            end_time - start_time
        ).total_seconds()

        if total_seconds <= interval_seconds:
            return []

        forward, inverse = self._get_transformers(
            route_segment
        )

        metric_line = transform(
            forward.transform,
            route_segment
        )

        total_distance = metric_line.length

        if total_distance <= 0:
            return []

        generated = []

        current_time = start_time + timedelta(
            seconds=interval_seconds
        )

        average_speed = (
            total_distance / total_seconds
        ) * 3.6

        while current_time < end_time:

            elapsed = (
                current_time - start_time
            ).total_seconds()

            fraction = elapsed / total_seconds

            target_distance = (
                fraction * total_distance
            )

            metric_point = metric_line.interpolate(
                target_distance
            )

            gps_point = transform(
                inverse.transform,
                metric_point
            )

            generated.append({

                "trackingId": None,

                "latitude": gps_point.y,
                "longitude": gps_point.x,

                "dtTracked": current_time,

                "trackingType": "INTERPOLATED",

                "pointSource": "INTERPOLATED",
                "isInterpolated": True,

                "movementStatus": "INT",

                "trackingAccuracy": None,

                "trackingSpeed": round(
                    average_speed, 2
                ),

                "interpolation": {

                    "fromTrackingId": (
                        start_record.trackingId
                    ),

                    "toTrackingId": (
                        end_record.trackingId
                    ),

                    "method": "DAILY_ROUTE_GEOMETRY",

                    "timeFraction": round(
                        fraction, 5
                    ),

                    "distanceAlongRouteM": round(
                        target_distance, 2
                    )
                }
            })

            current_time += timedelta(
                seconds=interval_seconds
            )

        return generated
