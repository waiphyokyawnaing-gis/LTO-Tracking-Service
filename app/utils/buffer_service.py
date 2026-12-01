from typing import Dict, Any, List, Tuple
from shapely.geometry import shape, mapping, LineString
import shapely.ops as ops
from pyproj import Transformer

class RouteBufferService:
    @staticmethod
    def create_corridor_polygon(route_geojson: Dict[str, Any], buffer_meters: float) -> Dict[str, Any]:
        """Creates a meter-accurate spatial buffer polygon around a GeoJSON LineString."""
        geom = shape(route_geojson)
        
        # Project geometry to EPSG:3857 (meters) for accurate buffering
        transformer_to_m = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
        transformer_to_deg = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
        
        geom_m = ops.transform(transformer_to_m.transform, geom)
        buffered_m = geom_m.buffer(buffer_meters)
        buffered_deg = ops.transform(transformer_to_deg.transform, buffered_m)
        
        return mapping(buffered_deg)