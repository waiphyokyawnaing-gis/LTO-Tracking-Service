import logging
from datetime import timedelta

from pyproj import CRS, Transformer
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import linemerge, substring, transform

logger = logging.getLogger(__name__)


class RouteInterpolationService:

    def __init__(self, snap_tolerance_m: float = 50.0):
        self.snap_tolerance_m = snap_tolerance_m

    @staticmethod
    def _prepare_lines(route_geometry):
        if route_geometry is None or route_geometry.is_empty:
            logger.warning("Route geometry is empty")
            return []

        if isinstance(route_geometry, LineString):
            return [route_geometry]

        if isinstance(route_geometry, MultiLineString):
            try:
                merged = linemerge(route_geometry)
                if isinstance(merged, LineString):
                    return [merged]
                if isinstance(merged, MultiLineString):
                    return list(merged.geoms)
            except Exception:
                logger.exception("Failed to merge route geometry")
                return list(route_geometry.geoms)

        logger.warning("Unsupported route geometry type: %s", route_geometry.geom_type)
        return []

    @staticmethod
    def _get_transformers(line):
        centroid = line.centroid
        local_crs = CRS.from_proj4(
            f"+proj=aeqd +lat_0={centroid.y} +lon_0={centroid.x} +datum=WGS84 +units=m +no_defs"
        )
        forward = Transformer.from_crs("EPSG:4326", local_crs, always_xy=True)
        inverse = Transformer.from_crs(local_crs, "EPSG:4326", always_xy=True)
        return forward, inverse

    def extract_segment(self, route_geometry, start_lon, start_lat, end_lon, end_lat):
        try:
            lines = self._prepare_lines(route_geometry)
            if not lines:
                return None

            candidates = []

            for original_line in lines:
                if original_line.length <= 0:
                    continue

                forward, inverse = self._get_transformers(original_line)
                metric_line = transform(forward.transform, original_line)
                start_point = transform(forward.transform, Point(start_lon, start_lat))
                end_point = transform(forward.transform, Point(end_lon, end_lat))

                start_snap = metric_line.distance(start_point)
                end_snap = metric_line.distance(end_point)

                if start_snap > self.snap_tolerance_m or end_snap > self.snap_tolerance_m:
                    continue

                start_distance = metric_line.project(start_point)
                end_distance = metric_line.project(end_point)

                if end_distance < start_distance:
                    metric_line = LineString(list(metric_line.coords)[::-1])
                    start_distance = metric_line.project(start_point)
                    end_distance = metric_line.project(end_point)

                if end_distance <= start_distance:
                    continue

                segment = substring(metric_line, start_distance, end_distance)
                if not isinstance(segment, LineString) or segment.length <= 0:
                    continue

                candidates.append({
                    "segment": transform(inverse.transform, segment),
                    "snapDistance": start_snap + end_snap,
                    "length": segment.length,
                })

            if not candidates:
                logger.warning(
                    "No matching route segment found | start=(%s,%s) end=(%s,%s)",
                    start_lat,
                    start_lon,
                    end_lat,
                    end_lon,
                )
                return None

            candidates.sort(key=lambda item: item["snapDistance"])
            return candidates[0]["segment"]

        except Exception:
            logger.exception("Error extracting route segment")
            raise

    def generate_points(
        self,
        route_segment,
        start_record,
        end_record,
        interval_seconds: int = 10,
        replay_type: str = "INTERPOLATED",
        route_confidence: str = "HIGH",
        method: str = "DAILY_ROUTE_GEOMETRY",
    ):
        try:
            if interval_seconds < 1:
                raise ValueError("interval_seconds must be greater than zero")

            if (
                route_segment is None
                or route_segment.is_empty
                or not isinstance(route_segment, LineString)
            ):
                return []

            start_id = getattr(start_record, "trackingId", None)
            end_id = getattr(end_record, "trackingId", None)
            start_time = start_record.dtTracked
            end_time = end_record.dtTracked

            total_seconds = (end_time - start_time).total_seconds()
            if total_seconds <= interval_seconds:
                return []

            forward, inverse = self._get_transformers(route_segment)
            metric_line = transform(forward.transform, route_segment)
            total_distance = metric_line.length

            # အမှတ်နှစ်ခု တူညီနေရင်လည်း (stationary) အချိန်အတိုင်း point ထုတ်ပေးနိုင်ရန်
            is_stationary = total_distance <= 0
            average_speed = 0.0 if is_stationary else (total_distance / total_seconds) * 3.6

            generated = []
            current_time = start_time + timedelta(seconds=interval_seconds)

            while current_time < end_time:
                elapsed = (current_time - start_time).total_seconds()
                fraction = min(max(elapsed / total_seconds, 0.0), 1.0)

                if is_stationary:
                    lon = start_record.trackingLongitude
                    lat = start_record.trackingLatitude
                    target_distance = 0.0
                else:
                    target_distance = fraction * total_distance
                    metric_point = metric_line.interpolate(target_distance)
                    gps_point = transform(inverse.transform, metric_point)
                    lon = gps_point.x
                    lat = gps_point.y

                generated.append({
                    "trackingId": None,
                    "latitude": lat,
                    "longitude": lon,
                    "dtTracked": current_time,
                    "trackingType": replay_type,
                    "pointSource": "INTERPOLATED",
                    "isInterpolated": True,
                    "movementStatus": "STA" if is_stationary else "INT",
                    "movementConfidence": route_confidence,
                    "trackingAccuracy": None,
                    "trackingSpeed": round(average_speed, 2),
                    "trackingHeading": None,
                    "interpolation": {
                        "fromTrackingId": start_id,
                        "toTrackingId": end_id,
                        "method": method,
                        "routeConfidence": route_confidence,
                        "timeFraction": round(fraction, 5),
                        "distanceAlongRouteM": round(target_distance, 2),
                    },
                })

                current_time += timedelta(seconds=interval_seconds)

            logger.info(
                "Interpolation completed | method=%s | from=%s to=%s | gap=%.1fs | "
                "distance=%.2fm | avgSpeed=%.2f km/h | points=%s",
                method,
                start_id,
                end_id,
                total_seconds,
                total_distance,
                average_speed,
                len(generated),
            )
            return generated

        except Exception:
            logger.exception(
                "Interpolation failed | from=%s | to=%s",
                getattr(start_record, "trackingId", None),
                getattr(end_record, "trackingId", None),
            )
            raise