from geoalchemy2.elements import WKTElement
from typing import Any
from zoneinfo import ZoneInfo
import logging

from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)

logger = logging.getLogger(__name__)

def merge_route_geometries(geometries: list[dict]) -> dict | None:
        merged_coordinates = []

        for geom in geometries:
            if not geom:
                continue

            geom_type = geom.get("type")
            coordinates = geom.get("coordinates", [])

            if geom_type == "LineString":
                if len(coordinates) >= 2:
                    merged_coordinates.append(coordinates)

            elif geom_type == "MultiLineString":
                for line in coordinates:
                    if len(line) >= 2:
                        merged_coordinates.append(line)

        if not merged_coordinates:
            return None

        return {
            "type": "MultiLineString",
            "coordinates": merged_coordinates,
        }

class LineStringService:
    def __init__(self):
        pass

    # 5. Create LineString
    @staticmethod
    def create_linestring(
            coordinates: list[tuple[float, float]]
        ) -> WKTElement | None:
            if len(coordinates) < 2:
                return None
    
            coordinate_text = ", ".join(
                f"{lon} {lat}"
                for lon, lat in coordinates
            )
    
            return WKTElement(
                f"LINESTRING({coordinate_text})",
                srid=4326
            )

    @staticmethod
    def create_multilinestring(
        geometries: list[dict[str, Any]],
    ) -> WKTElement | None:

        merged = merge_route_geometries(geometries)

        if not merged:
            return None

        lines = []

        for line in merged["coordinates"]:

            coordinate_text = ", ".join(
                f"{lon} {lat}"
                for lon, lat in line
            )

            lines.append(f"({coordinate_text})")

        if not lines:
            return None

        wkt = f"MULTILINESTRING({', '.join(lines)})"

        return WKTElement(wkt, srid=4326)


    
