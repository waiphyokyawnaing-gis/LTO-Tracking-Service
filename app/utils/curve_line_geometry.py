import math
from typing import Any

from pyproj import Geod


def create_curved_linestring(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    arc_ratio: float = 0.15,
    curve_points: int = 30,
    arc_direction: int = 1,
) -> dict[str, Any]:
    """
    Generate a quadratic Bezier curved LineString between two
    geographic coordinates.

    Parameters:
        origin_lat: Origin latitude
        origin_lon: Origin longitude
        dest_lat: Destination latitude
        dest_lon: Destination longitude
        arc_ratio: Arc height relative to line length.
                   0.15 means 15% of the distance.
        curve_points: Number of curve segments.
        arc_direction: 1 = left, -1 = right.

    Returns:
        GeoJSON-compatible LineString geometry.
    """

    # Validate coordinates
    if not -90 <= origin_lat <= 90:
        raise ValueError("Invalid origin latitude")

    if not -180 <= origin_lon <= 180:
        raise ValueError("Invalid origin longitude")

    if not -90 <= dest_lat <= 90:
        raise ValueError("Invalid destination latitude")

    if not -180 <= dest_lon <= 180:
        raise ValueError("Invalid destination longitude")

    if arc_ratio < 0:
        raise ValueError("arc_ratio must be non-negative")

    if curve_points < 2:
        raise ValueError("curve_points must be at least 2")

    if arc_direction not in (-1, 1):
        raise ValueError("arc_direction must be 1 or -1")

    # WGS84 ellipsoid
    geod = Geod(ellps="WGS84")

    # Calculate geodesic distance and azimuth
    azimuth, _, distance = geod.inv(
        origin_lon,
        origin_lat,
        dest_lon,
        dest_lat
    )

    if distance < 0.01:
        raise ValueError("Origin and destination are too close")

    # Local coordinate system relative to origin.
    # X = East, Y = North.
    origin = (0.0, 0.0)

    end_x = distance * math.sin(math.radians(azimuth))
    end_y = distance * math.cos(math.radians(azimuth))

    # Midpoint
    mid_x = (origin[0] + end_x) / 2
    mid_y = (origin[1] + end_y) / 2

    # Perpendicular unit vector
    dx = end_x - origin[0]
    dy = end_y - origin[1]

    perp_x = -dy / distance
    perp_y = dx / distance

    # Control point
    arc_height = distance * arc_ratio

    control_x = (
        mid_x + perp_x * arc_height * arc_direction
    )

    control_y = (
        mid_y + perp_y * arc_height * arc_direction
    )

    # Generate Bezier coordinates
    coordinates = []

    for i in range(curve_points + 1):

        t = i / curve_points

        one_minus_t = 1 - t

        x = (
            one_minus_t**2 * origin[0]
            + 2 * one_minus_t * t * control_x
            + t**2 * end_x
        )

        y = (
            one_minus_t**2 * origin[1]
            + 2 * one_minus_t * t * control_y
            + t**2 * end_y
        )

        # Convert local coordinates back to WGS84
        point_azimuth = math.degrees(
            math.atan2(x, y)
        )

        point_distance = math.hypot(x, y)

        lon, lat, _ = geod.fwd(
            origin_lon,
            origin_lat,
            point_azimuth,
            point_distance
        )

        coordinates.append([lon, lat])

    return {
        "type": "LineString",
        "coordinates": coordinates
    }
