from typing import Dict, Any, List, Optional
from math import radians, sin, cos, sqrt, atan2
from shapely.geometry import Point, shape, mapping
from shapely.ops import transform, unary_union
from pyproj import CRS, Transformer


def distance_meters(
    lon1: float,
    lat1: float,
    lon2: float,
    lat2: float
) -> float:
    """
    Calculate straight-line distance in meters
    using the Haversine formula.
    """

    earth_radius = 6371000.0

    lat1_rad = radians(lat1)
    lat2_rad = radians(lat2)

    dlat = lat2_rad - lat1_rad
    dlon = radians(lon2 - lon1)

    a = (
        sin(dlat / 2) ** 2
        +
        cos(lat1_rad)
        * cos(lat2_rad)
        * sin(dlon / 2) ** 2
    )

    c = 2 * atan2(
        sqrt(a),
        sqrt(1 - a)
    )

    return earth_radius * c

def _point_from_contract(
    contract: Dict[str, Any],
) -> Optional[Point]:

    lat = contract.get("lat")
    lon = contract.get("lon")

    if lat is None:
        lat = contract.get("latitude")

    if lon is None:
        lon = contract.get("longitude")

    if lat is None or lon is None:
        return None

    return Point(
        float(lon),
        float(lat),
    )


def _distance_meters(
    point_a: Point,
    point_b: Point,
) -> float:
    """
    Accurate local metric distance.
    """

    centroid = point_a.union(
        point_b
    ).centroid

    local_crs = CRS.from_proj4(
        f"+proj=aeqd "
        f"+lat_0={centroid.y} "
        f"+lon_0={centroid.x} "
        f"+datum=WGS84 "
        f"+units=m "
        f"+no_defs"
    )

    transformer = Transformer.from_crs(
        "EPSG:4326",
        local_crs,
        always_xy=True,
    )

    a = transform(
        transformer.transform,
        point_a,
    )

    b = transform(
        transformer.transform,
        point_b,
    )

    return float(
        a.distance(b)
    )

def find_nearest_stop(
    candidate: Dict[str, Any],
    gps_stops: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:

    client_point = _point_from_contract(
        candidate
    )

    if client_point is None:
        return None

    nearest_stop = None
    nearest_distance = float("inf")

    for index, stop in enumerate(gps_stops):

        lat = stop.get("lat")
        lon = stop.get("lon")

        if lat is None:
            lat = stop.get("latitude")

        if lon is None:
            lon = stop.get("longitude")

        if lat is None or lon is None:
            continue

        stop_point = Point(
            float(lon),
            float(lat),
        )

        distance_m = _distance_meters(
            client_point,
            stop_point,
        )

        if distance_m < nearest_distance:

            nearest_distance = distance_m

            nearest_stop = {
                **stop,
                "_index": index,
                "distance_m": distance_m,
                "stop_lat": float(lat),
                "stop_lon": float(lon),
            }

    return nearest_stop