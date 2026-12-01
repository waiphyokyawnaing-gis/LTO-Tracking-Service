from shapely.geometry import shape, Point, mapping
from shapely.geometry.base import BaseGeometry
from typing import List, Dict, Any, Tuple
from app.schemas.service_area import ContractLocation

class IntersectService:
    @staticmethod
    def create_clipped_rings(polygons: List[Tuple[float, BaseGeometry]]) -> List[Tuple[float, BaseGeometry]]:
        """
        Takes raw concentric Shapely geometries sorted from smallest value to largest value
        (e.g., [(500, poly500), (1000, poly1000), (1500, poly1500)])
        and subtracts the inner polygons from the outer ones to create non-overlapping donut shapes.
        """
        clipped_results = []
        accumulated_inner_shape = None

        for val, poly in polygons:
            if poly is None or poly.is_empty:
                continue
            
            if accumulated_inner_shape is None:
                # Innermost polygon stays solid (0 - 500m)
                clipped_poly = poly
                accumulated_inner_shape = poly
            else:
                # Subtract accumulated inner shapes to make a donut ring (500m - 1000m, 1000m - 1500m)
                clipped_poly = poly.difference(accumulated_inner_shape)
                accumulated_inner_shape = accumulated_inner_shape.union(poly)
            
            if not clipped_poly.is_empty:
                clipped_results.append((val, clipped_poly))

        return clipped_results

    @staticmethod
    def assign_contracts_to_polygons(
        clipped_polygons: List[Tuple[float, BaseGeometry]], 
        contracts: List[ContractLocation]
    ) -> Dict[float, List[ContractLocation]]:
        """
        Intersects contract coordinates against each clipped polygon ring.
        Returns a mapping of {value: [ContractLocation, ...]}
        """
        assignments = {val: [] for val, _ in clipped_polygons}
        
        # Convert contracts to Shapely Points
        contract_points = [(c, Point(c.lon, c.lat)) for c in contracts]

        for val, poly_geom in clipped_polygons:
            for contract, pt in contract_points:
                if poly_geom.contains(pt):
                    assignments[val].append(contract)

        return assignments