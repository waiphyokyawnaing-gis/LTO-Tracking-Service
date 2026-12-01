import alphashape
from shapely.geometry import mapping, MultiPoint, Polygon
from typing import List, Tuple, Dict, Any, Optional
from app.config import settings

class PolygonService:
    @staticmethod
    def build_concave_hull(points: List[Tuple[float, float]], alpha: float = settings.ALPHA_SHAPE_PARAM) -> Optional[Dict[str, Any]]:
        """
        Takes a list of valid (lon, lat) coordinates and builds a GeoJSON Polygon using Alpha Shapes.
        """
        if len(points) < 4:
            return None
            
        try:
            # Generate concave hull
            shape = alphashape.alphashape(points, alpha)
            
            # Handle cases where result is a MultiPolygon or GeometryCollection
            if not shape.is_empty and shape.geom_type != "Polygon":
                shape = shape.convex_hull # Fallback to convex hull if geometry fractures
                
            if shape.is_empty or shape.geom_type != "Polygon":
                return None
                
            return mapping(shape)
        except Exception:
            # Fallback to simple Convex Hull on edge cases
            mp = MultiPoint(points)
            return mapping(mp.convex_hull)